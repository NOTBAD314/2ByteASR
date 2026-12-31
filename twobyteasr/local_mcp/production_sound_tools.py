"""MCP declarations of the tools in production_sound (2026-12-22)."""
from __future__ import annotations

from mcp.server.mcpserver import Context


def register_sound_tools(server, call):
    """Declare the tools on ``server``; ``call`` forwards one request to the app."""
    read = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
    write = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

    @server.tool(annotations=read)
    def list_sounds(ctx: Context, query: str = "") -> dict:
        """Sounds that add_sounds can place. First the user's own files from the app's asset library (give
        `file` to add_sounds; role music = their folder or name says it is music), then the effects the app
        makes itself (give `sound`), with their length, when their loudest moment comes and what they suit.
        Prefer the user's own sounds when one fits. query searches the user's files by name, pinyin or tag;
        the made ones are always listed. Changes nothing."""
        return call("list_sounds", ctx, query=query)

    @server.tool(annotations=write)
    def add_sounds(ctx: Context, project_id: str, revision: int, sounds: list[dict], why: str = "",
                   asked: bool = False) -> dict:
        """Put sound effects and music on the timeline at measured levels; one undo step, one row per sound in
        the user's list of edits. Each sound is an object:
        - sound: a made effect's id from list_sounds (hit, riser, whoosh …), or file: absolute path of an audio
          file. With both, the made one is used only if the file is too quiet to be raised.
        - at_s: timeline seconds. land: "start" (default) begins there; "peak" puts the sound's loudest moment
          there. "peak" is the safe choice for the user's own effects, which often have silence in front, for a
          riser that ends on a reveal, and for a whoosh on a cut.
        - from_s: seconds into the file where it starts (default 0), such as the bar a song should come in at.
          The level is measured on the part that is heard, and "peak" means the loudest moment after from_s.
        - role: "effect" (default) or "music". end_s: cut it off there; music without end_s runs to the end of
          the song or of the film (it is not looped). Music that is cut off fades out over 1.5 s, and one that
          starts inside the song fades in over 0.03 s; the user can change both fades on the clip.
        - offset_db: -1.5 to 1.5, and effects of one call at most 1.5 apart. Leave it out normally.
        - moment: what happens on screen there in a few words, for the user's list (e.g. "出金那一下").
        - why: the reason for this one sound, when the call's why does not fit it.
        You do not set volumes: an effect's loudest 0.1 s goes 4 dB under the median spoken line, music 12 dB
        under it from end to end, one volume without ducking. If no line can be heard a fixed level is used and
        the note says so. You cannot hear the result: say what you placed and ask the user to listen.
        Runs as a job: poll get_job. Its result gives file, at_s, gain_db, measured_db and target_db of each
        sound, and for effects loudest_at_s, when it is loudest on the timeline: compare it with the moment you
        meant, and read the notes. Refused: a sound the user took back near that time, and the same sound within
        0.3 s of one that is there already (several in one call may be that close). asked=true only when the
        user asked for it. why: the reason, shown to the user."""
        return call("add_sounds", ctx, project_id=project_id, revision=revision, sounds=sounds, why=why, asked=asked)

    @server.tool(annotations=write)
    def lower_loud_lines(ctx: Context, project_id: str, revision: int, cue_ids: list[str] | None = None,
                         to_db: float | None = None, why: str = "", asked: bool = False) -> dict:
        """Bring shouted lines down: the recording is cut in the pauses beside each line and that piece's own
        volume is set; everything else keeps its volume. Without cue_ids: every line more than 6 dB above the
        median line. to_db: the level the line's loudest 0.1 s should reach (default: 3 dB above the median).
        One undo step, one row per line in the user's list; taking a row back restores the volume and leaves the
        cuts, which do not change the picture. Runs as a job: poll get_job; the result lists lowered
        (measured_db, change_db) and skipped lines with the reason. Game sound mixed into the recording is
        measured and lowered with the voice. A line whose volume the user restored is skipped; asked=true only
        when the user asked for it."""
        return call("lower_loud_lines", ctx, project_id=project_id, revision=revision, cue_ids=cue_ids, to_db=to_db,
                    why=why, asked=asked)
