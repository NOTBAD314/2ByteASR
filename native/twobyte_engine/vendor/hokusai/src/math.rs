//! The transcendental functions the engine uses, from the `libm` crate instead of the platform's C
//! library (2ByteASR). The platform's picks code by CPU, with fused multiply-add where there is one;
//! a last-digit difference there can move a dab count past a threshold and scatter the rest of the
//! stroke differently. With these a stroke has the same dabs on every machine.

pub trait Math: Copy {
    fn m_exp(self) -> Self;
    fn m_ln(self) -> Self;
    fn m_sin(self) -> Self;
    fn m_cos(self) -> Self;
    fn m_hypot(self, other: Self) -> Self;
    fn m_atan2(self, other: Self) -> Self;
    fn m_powf(self, power: Self) -> Self;
}

macro_rules! math {
    ($float:ty, $exp:ident, $ln:ident, $sin:ident, $cos:ident, $hypot:ident, $atan2:ident, $pow:ident) => {
        impl Math for $float {
            #[inline]
            fn m_exp(self) -> Self {
                libm::$exp(self)
            }
            #[inline]
            fn m_ln(self) -> Self {
                libm::$ln(self)
            }
            #[inline]
            fn m_sin(self) -> Self {
                libm::$sin(self)
            }
            #[inline]
            fn m_cos(self) -> Self {
                libm::$cos(self)
            }
            #[inline]
            fn m_hypot(self, other: Self) -> Self {
                libm::$hypot(self, other)
            }
            #[inline]
            fn m_atan2(self, other: Self) -> Self {
                libm::$atan2(self, other)
            }
            #[inline]
            fn m_powf(self, power: Self) -> Self {
                libm::$pow(self, power)
            }
        }
    };
}

math!(f32, expf, logf, sinf, cosf, hypotf, atan2f, powf);
math!(f64, exp, log, sin, cos, hypot, atan2, pow);
