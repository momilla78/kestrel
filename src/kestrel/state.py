"""JSON documents on S3, or in a local directory for tests and dry runs."""
import json
from pathlib import Path


class DirStore:
    def __init__(self, root: Path):
        self.root = Path(root)

    def load(self, key: str):
        path = self.root / key
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def save(self, key: str, value) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


class S3Store:
    def __init__(self, bucket: str):
        import boto3  # in the Lambda runtime; not needed locally

        self.bucket = bucket
        self.s3 = boto3.client("s3")

    def load(self, key: str):
        try:
            body = self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except self.s3.exceptions.NoSuchKey:
            return None
        return json.loads(body)

    def save(self, key: str, value) -> None:
        self.s3.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=json.dumps(value, ensure_ascii=False).encode(),
            ContentType="application/json",
        )
