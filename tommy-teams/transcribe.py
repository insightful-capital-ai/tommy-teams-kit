"""Transcribe one audio file with Hermes' own speech-to-text. Prints JSON. Run with Hermes' Python."""
import json, os, sys
sys.path.insert(0, os.path.expanduser("~/.hermes/hermes-agent"))
os.environ.setdefault("HERMES_HOME", os.path.expanduser("~/.hermes"))
sys._hermes_pin_default_home = True
import hermes_bootstrap  # noqa: F401  (sets up Hermes' packages)
from speech.transcription.transcriber import transcribe_audio
res = transcribe_audio(sys.argv[1])
print("TOMMY_STT " + json.dumps({k: res.get(k) for k in ("success", "transcript", "text", "error", "provider")}))
