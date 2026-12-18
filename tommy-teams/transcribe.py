"""Transcribe one audio file with Hermes' own speech-to-text. Prints JSON. Run with Hermes' Python."""
import json, os, sys
sys.path.insert(0, os.path.expanduser("~/.hermes/hermes-agent"))
os.environ.setdefault("HERMES_HOME", os.path.expanduser("~/.hermes"))
sys._hermes_pin_default_home = True
sys.path.append(os.path.dirname(os.path.abspath(__file__)))    # -I leaves this folder off the path
import hermes_env  # noqa: E402
hermes_env.need("yaml")                                        # makes Hermes' own packages importable, on any Hermes version
from speech.transcription.transcriber import transcribe_audio
res = transcribe_audio(sys.argv[1])
print("TOMMY_STT " + json.dumps({k: res.get(k) for k in ("success", "transcript", "text", "error", "provider")}))
