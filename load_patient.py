import json
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent


def load_patient():
    patient_file = PROJECT_DIR / "data" / "patients" / "patient_001.json"
    notes_folder = PROJECT_DIR / "data" / "notes" / "patient_001"

    with patient_file.open(encoding="utf-8") as file:
        patient = json.load(file)

    notes = []
    for note_file in sorted(notes_folder.glob("*.txt")):
        notes.append(note_file.read_text(encoding="utf-8"))

    return patient, notes


if __name__ == "__main__":
    patient, notes = load_patient()

    print("Patient:", patient["name"])
    print("Admission reason:", patient["admission_reason"])
    print("Lab records:", len(patient["labs"]))
    print("Vital readings:", len(patient["vitals"]))
    print("Progress notes:", len(notes))

    for note in notes:
        print("\n--- Progress note ---")
        print(note)
