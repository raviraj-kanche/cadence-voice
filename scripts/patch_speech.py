"""Install the streaming hooks in the pinned local Fish speech checkout."""
from pathlib import Path
p = Path("vendor/speech/fish_speech_mlx/generate.py")
code = p.read_text()
if "cancelled=None," not in code:
    code = code.replace("text_token_count: Optional[int] = None,", "text_token_count: Optional[int] = None,\n             cancelled=None,")
    code = code.replace("for step in range(max_new_tokens):", "for step in range(max_new_tokens):\n        if cancelled and cancelled():\n            break")
    assert "if cancelled and cancelled()" in code and "cancelled=None," in code
if "on_frames=None," not in code:
    code = code.replace("cancelled=None,", "cancelled=None, on_frames=None,")
    code = code.replace("        n_generated += 1", """        n_generated += 1
        if on_frames and (n_generated == 12 or n_generated % 36 == 0):
            on_frames(out_codes[1:, :n_generated])""")
    assert "on_frames(out_codes" in code
# The first six frames give roughly 267 ms of audio. Follow with
# another six before increasing the stride as the playback queue fills.
schedule = "(n_generated in (6, 12, 22, 38, 60) or (n_generated >= 88 and (n_generated - 88) % 28 == 0))"
for old in ("(n_generated == 12 or n_generated % 36 == 0)",
            "(n_generated in (16, 32, 52) or (n_generated >= 76 and (n_generated - 76) % 28 == 0))"):
    code = code.replace(old, schedule)
if schedule not in code:
    raise RuntimeError("Unexpected Fish speech streaming implementation")
if code != p.read_text():
    p.write_text(code)
