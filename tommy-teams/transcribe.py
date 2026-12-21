"""Transcribe one audio file with Hermes' own speech-to-text. Prints one line: TOMMY_STT {json}.

    transcribe.py <audio file>     transcribe it (this is how the watcher turns a Teams voice message into text)
    transcribe.py --selftest       make a short spoken clip with the Mac's own voice and transcribe it, to show
                                   that voice messages will work. Exit 0 when the words come back, 1 when not.

Run with Hermes' Python (or any Python: hermes_env finds Hermes' packages). Nothing is sent to Teams.
"""
import json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.expanduser("~/.hermes/hermes-agent"))
os.environ.setdefault("HERMES_HOME", os.path.expanduser("~/.hermes"))
sys._hermes_pin_default_home = True
sys.path.append(os.path.dirname(os.path.abspath(__file__)))    # -I leaves this folder off the path
import hermes_env  # noqa: E402
hermes_env.need("yaml")                                        # makes Hermes' own packages importable, on any Hermes version

SAMPLE = "Please check the calendar for Thursday afternoon."
HEARD = ("calendar", "thursday")                               # words that must come back for the self-test to pass
FIX = ("Hermes has no working speech-to-text. Run `./setup.sh voice` from the kit, which switches it on and installs "
       "Local Whisper. By hand, as the Mac user who owns Hermes: run `hermes tools`, "
       "choose Speech-to-Text, then Local Whisper (free, runs on this Mac; about 150 MB on first use). A cloud "
       "provider also works: put GROQ_API_KEY or VOICE_TOOLS_OPENAI_KEY in ~/.hermes/.env and set stt.provider in "
       "~/.hermes/config.yaml. Also check that stt.enabled is true there. Then run this again.")


def stt_enabled():
    try:
        yaml = hermes_env.need("yaml")
        with open(os.path.join(os.environ["HERMES_HOME"], "config.yaml")) as f:
            stt = (yaml.safe_load(f) or {}).get("stt") or {}
        return stt.get("enabled", True) is not False, stt.get("provider") or "auto"
    except Exception:
        return True, "auto"


def transcribe(path):
    from speech.transcription.transcriber import transcribe_audio
    res = transcribe_audio(path)
    return {k: res.get(k) for k in ("success", "transcript", "text", "error", "provider")}


def selftest():
    on, provider = stt_enabled()
    if not on:
        return {"success": False, "error": "stt.enabled is false in ~/.hermes/config.yaml. " + FIX, "provider": provider}
    if not (shutil.which("say") and shutil.which("afconvert")):
        return {"success": None, "error": "no `say`/`afconvert` on this machine to make a test clip (not a Mac?)",
                "provider": provider}
    folder = tempfile.mkdtemp(prefix="stt-selftest-")
    try:
        aiff, m4a = os.path.join(folder, "t.aiff"), os.path.join(folder, "t.m4a")
        subprocess.run(["say", "-o", aiff, SAMPLE], check=True, timeout=60)
        subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", aiff, m4a], check=True, timeout=60)  # Teams sends .m4a
        res = transcribe(m4a)
    except Exception as e:
        res = {"success": False, "error": f"{type(e).__name__}: {e}", "provider": provider}
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    said = (res.get("transcript") or res.get("text") or "").lower()
    if res.get("success") and all(w in said for w in HEARD):
        return {"success": True, "transcript": said, "provider": res.get("provider")}
    if res.get("success") and said:
        why = (f"Speech-to-text runs but heard {said!r} instead of {SAMPLE!r}. Check stt.language and stt.model in "
               "~/.hermes/config.yaml (a larger local model hears better), then run this again.")
    else:
        why = f"{res.get('error') or 'no words came back'}. {FIX}"
    return {"success": False, "transcript": said, "error": why, "provider": res.get("provider") or provider}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if sys.argv[1] == "--selftest":
        out = selftest()
        print("TOMMY_STT " + json.dumps(out))
        sys.exit(0 if out["success"] else 2 if out["success"] is None else 1)
    print("TOMMY_STT " + json.dumps(transcribe(sys.argv[1])))
