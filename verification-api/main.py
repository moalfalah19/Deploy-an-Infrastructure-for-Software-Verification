import subprocess
from fastapi import FastAPI

app = FastAPI()

@app.get("/")
def home():
    return {"message": "Verification API is running"}

@app.post("/verify")
def verify():
    result = subprocess.run(
        ["../verification-runner/run-tlc.sh", "../Counter.tla"],
        capture_output=True,
        text=True
    )

    if "Verification result: PASS" in result.stdout:
        return {"status": "PASS"}
    else:
        return {"status": "FAIL"}