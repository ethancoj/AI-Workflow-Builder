# Merchant configuration and NLU comparison

Use start-local-preview.cmd on the project workstation, then open http://127.0.0.1:18089/?profile=Salon. The examples share a single preview merchant and test calendar. The profile selector opens a fresh tab. For a custom merchant open Settings, select the Appointment node and edit the catalogue. Set one duration per service in matching order. Separate services and areas with commas.

Enter one alternate-name mapping per line. For example, a tailor can list Alterations and Bukit Bintang and set these in the service and area fields respectively.

    Alterations = potong seluar
    Bukit Bintang = bb

Automatic synonyms apply only to supported names in runtime/catalogue.py. Other names need merchant input. Conflicting names within a list cause a runtime configuration error. A new revision requires a fresh chat. Existing confirmed visits use their original scheduling snapshot.

## Reproduction

From apps/api with the API dependencies available, run python -m pytest -q. Set APPOINTMENT_LLM_PORT to the port of the local Qwen3.5-4B Q4_K_M server (18085 on this workstation). Run python -m tests.evaluate_industries results.json and python -m tests.probe_industries conversations.json. Use new output paths. The second command needs the running V9 preview, its bundled presets and available slots. No cloud key is needed.

The first comparison uses the same single-turn input in every arm. Basic rules retain pre-existing patterns including PJ. The next arm also includes catalogue defaults and explicit merchant aliases. The hybrid arm adds the local action classifier and the guarded refinement function. A failed model call falls back to rules. Check the providers field. The model name describes this workstation's configuration. No weights change.

Cases in tests/fixtures/industry_eval.json encode intent, text, service index and area index in the corresponding example. An index of -1 means absent. These are AI-authored development examples and labels chosen with knowledge of the vocabulary. They cover only four intents. They do not test open-domain generalisation or measure real customer accuracy. No independent human or blind evaluation is implied. The 194 automated tests and four loopback conversations are separate engineering checks.
