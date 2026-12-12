//! Pen events to samples: smoothing, pressure made up from speed, and rounding to whole numbers.
//!
//! All of it happens once, while recording. What is stored is the result, so a stroke never changes
//! when these rules do.

use kurbo::Point;

use crate::json::{self, invalid};
use crate::stroke::{POSITION, PRESSURE, Sample};
use crate::{Error, MAX_SAMPLES};

/// One pen event: pixels, pressure 0..1, degrees, milliseconds on any clock.
#[derive(Clone, Copy, Debug)]
pub struct PenEvent {
    pub x: f64,
    pub y: f64,
    pub pressure: f64,
    pub tilt_x: f64,
    pub tilt_y: f64,
    pub rotation: f64,
    pub time_ms: f64,
}

/// How shaky lines are evened out.
#[derive(Clone, Copy, Debug)]
enum Filter {
    None,
    /// The 1 euro filter (Casiez, Roussel, Vogel 2012): steady when slow, direct when fast. Works on
    /// the speed of the pen rather than of x and y, so it does not prefer directions.
    OneEuro { min_cutoff: f64, beta: f64, d_cutoff: f64 },
    /// The brush hangs on a string of this many pixels and only moves when it is taut.
    String { length: f64 },
}

#[derive(Debug)]
pub(crate) struct Recorder {
    filter: Filter,
    /// End exactly where the pen was lifted.
    catch_up: bool,
    simulate: bool,
    size: f64,
    /// The last event, and the smoothed state after it.
    last: Option<(PenEvent, Point)>,
    velocity: kurbo::Vec2,
    pressure: f64,
    start_ms: f64,
    /// Milliseconds given out so far, and the last sample.
    given: Option<(f64, Sample)>,
    /// An event too close to the sample before to get a millisecond of its own.
    waiting: Option<(Point, f64)>,
    count: usize,
}

/// perfect-freehand's rate at which made-up pressure follows the speed, per sixtieth of a second.
const PRESSURE_RATE: f64 = 0.275;
const SIXTIETH_MS: f64 = 1000.0 / 60.0;

impl Recorder {
    pub fn parse(text: &str, size: f64) -> Result<Self, Error> {
        let value = json::parse(text)?;
        let fields = ["filter", "min_cutoff", "beta", "d_cutoff", "length", "catch_up", "pressure"];
        let map = json::object(&value, "record", &fields)?;
        let filter = match json::choice(map, "filter", "record", &["none", "one_euro", "string"])? {
            "one_euro" => Filter::OneEuro {
                min_cutoff: json::number(map, "min_cutoff", "record", (0.01, 1000.0), Some(1.5))?,
                beta: json::number(map, "beta", "record", (0.0, 100.0), Some(0.02))?,
                d_cutoff: json::number(map, "d_cutoff", "record", (0.01, 1000.0), Some(1.0))?,
            },
            "string" => Filter::String { length: json::number(map, "length", "record", (0.0, 10_000.0), Some(20.0))? },
            _ => Filter::None,
        };
        Ok(Self {
            filter,
            catch_up: json::boolean(map, "catch_up", "record", true)?,
            simulate: json::choice(map, "pressure", "record", &["device", "simulate"])? == "simulate",
            size,
            last: None,
            velocity: kurbo::Vec2::ZERO,
            pressure: 0.5,
            start_ms: 0.0,
            given: None,
            waiting: None,
            count: 0,
        })
    }

    fn smoothed(&mut self, event: &PenEvent, seconds: f64) -> Point {
        let here = Point::new(event.x, event.y);
        let Some((before, at)) = self.last else { return here };
        match self.filter {
            Filter::None => here,
            Filter::String { length } => {
                let pull = here - at;
                let distance = libm::hypot(pull.x, pull.y);
                if distance <= length { at } else { at + pull * ((distance - length) / distance) }
            }
            Filter::OneEuro { min_cutoff, beta, d_cutoff } => {
                if seconds <= 0.0 {
                    return at;
                }
                let alpha = |cutoff: f64| 1.0 / (1.0 + 1.0 / (2.0 * std::f64::consts::PI * cutoff * seconds));
                let raw = (here - Point::new(before.x, before.y)) / seconds;
                self.velocity += (raw - self.velocity) * alpha(d_cutoff);
                let cutoff = min_cutoff + beta * libm::hypot(self.velocity.x, self.velocity.y);
                at + (here - at) * alpha(cutoff)
            }
        }
    }

    /// Takes an event; returns the sample to draw, if it makes one.
    pub fn push(&mut self, event: PenEvent) -> Result<Option<Sample>, Error> {
        let numbers = [event.x, event.y, event.pressure, event.tilt_x, event.tilt_y, event.rotation, event.time_ms];
        if numbers.iter().any(|number| !number.is_finite()) {
            return Err(invalid("samples", "every number must be finite"));
        }
        if self.count >= MAX_SAMPLES {
            return Ok(None);
        }
        let event = PenEvent { x: event.x.clamp(-1e6, 1e6), y: event.y.clamp(-1e6, 1e6), ..event };
        let elapsed = match self.last {
            Some((before, _)) => (event.time_ms - before.time_ms).max(0.0),
            None => {
                self.start_ms = event.time_ms;
                0.0
            }
        };
        let event = PenEvent { time_ms: self.last.map_or(event.time_ms, |(before, _)| before.time_ms + elapsed), ..event };
        let at = self.smoothed(&event, elapsed / 1000.0);
        if self.simulate {
            if let Some((_, before)) = self.last.filter(|_| elapsed > 0.0) {
                let frames = elapsed / SIXTIETH_MS;
                let moved = at - before;
                let speed = (libm::hypot(moved.x, moved.y) / frames / self.size).min(1.0);
                self.pressure += (1.0 - speed - self.pressure) * (speed * PRESSURE_RATE * frames).min(1.0);
            }
        } else {
            self.pressure = event.pressure.clamp(0.0, 1.0);
        }
        self.last = Some((event, at));
        Ok(self.give(at, 0.0))
    }

    /// Makes the sample at `at`, or keeps it waiting when no millisecond has passed.
    fn give(&mut self, at: Point, at_least: f64) -> Option<Sample> {
        let (event, _) = self.last?;
        let time = (event.time_ms - self.start_ms).round();
        let (dt, time) = match self.given {
            None => (0.0, time),
            Some((before, _)) => {
                let dt = (time - before).max(at_least).min(3_600_000.0);
                if dt < 1.0 {
                    self.waiting = Some((at, self.pressure));
                    return None;
                }
                (dt, before + dt)
            }
        };
        let sample = Sample {
            x64: (at.x * POSITION).round() as i32,
            y64: (at.y * POSITION).round() as i32,
            p1024: (self.pressure * PRESSURE).round() as i16,
            tilt_x: event.tilt_x.round().clamp(-90.0, 90.0) as i16,
            tilt_y: event.tilt_y.round().clamp(-90.0, 90.0) as i16,
            rotation: (event.rotation.round().rem_euclid(360.0)) as i16,
            dt_ms: dt as u32,
        };
        self.given = Some((time, sample));
        self.waiting = None;
        self.count += 1;
        Some(sample)
    }

    /// The pen was lifted: the last sample, where there is one to add.
    pub fn finish(&mut self) -> Option<Sample> {
        let (event, at) = self.last?;
        let (_, given) = self.given?;
        let end = if self.catch_up { Point::new(event.x, event.y) } else { at };
        let moved = (end.x * POSITION).round() as i32 != given.x64 || (end.y * POSITION).round() as i32 != given.y64;
        if moved || self.waiting.is_some() { self.give(end, 1.0) } else { None }
    }
}
