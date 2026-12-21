# Early offline rehearsal 0.1.0a2

Practice pausing or taking over a fictional conversation. This CPU-only example has no dialing, mailbox, speech recognition or cloud transport. A proposed change stays pending until a person decides what to do. The classifier's greeting labels are estimates.

Run on Linux with Python 3.10, SQLite and venv. Use a new installation directory.

```sh
sh verify.sh
sh install.sh "$PWD/trial"
export EARLY_DEMO_HOME="$PWD/practice"
trial/sol-early demo
trial/sol-early hold --revision 1
trial/sol-early status
trial/sol-early resume --revision 2
trial/sol-early takeover --revision 3
trial/sol-early end --revision 4
```

Use `desktop` with Tk for the same controls. Alt+R refreshes, Alt+P pauses, Alt+U resumes, Alt+T takes over and Alt+E ends. A stale revision fails. Refresh before acting again. Start a new exercise with `demo --request second`. The optional `speech` command uses system eSpeak to write a synthetic WAV without playback. The optional status service template prints simulation state every 30 seconds. Installation leaves services disabled.

The optional observer source and native telemetry filter are separate from the demo. They require a separately registered native messaging host and browser site permission. Keep them unregistered for rehearsal. Use only synthetic data. The offline schema in schemas/simulation.json describes the action and revision pair. It does not grant permission to operate a phone.

## Release and restore

This alpha adds an offline control schema and fixture-only installation check. No Python packages are required. Python, Tk, eSpeak and the browser are external system components. No model, recording or third-party binary is included. Keep the previous install and its data directory together. Restore by selecting that directory with EARLY_DEMO_HOME and launching the previous executable. Schema 1 stores simulation state only.
