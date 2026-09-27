import tempfile
import subprocess
from fastapi import FastAPI, UploadFile, File

app = FastAPI()


@app.get("/")
def home():
    return {"message": "Verification API is running"}


@app.post("/verify")
async def verify(
    tla_file: UploadFile = File(...),
    cfg_file: UploadFile = File(...)
):
    tla_content = await tla_file.read()
    cfg_content = await cfg_file.read()

    with tempfile.TemporaryDirectory() as temp_dir:
        tla_path = f"{temp_dir}/{tla_file.filename}"
        cfg_path = f"{temp_dir}/{cfg_file.filename}"
        with open(tla_path, "wb") as f:
            f.write(tla_content)

        with open(cfg_path, "wb") as f:
            f.write(cfg_content)

        result = subprocess.run(
            ["../verification-runner/run-tlc.sh", tla_path],
            capture_output=True,
            text=True
        )

        output = result.stdout

        if "Verification result: PASS" in output:
            status = "PASS"
        else:
            status = "FAIL"

        return {
            "status": status,
            "output": output
        }