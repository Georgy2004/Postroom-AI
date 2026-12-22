import hmac
import json
import uuid

import chat
import recruiting as jobs
import storage as s


def test_partner_validation_dedup_and_job_isolation(client, profile, monkeypatch):
    uid, cid = profile
    monkeypatch.setenv("DEMO_KEY", "example-key")
    jobs.CONFIG.write_text(
        json.dumps(
            {
                "123": {
                    "secret_env": "DEMO_KEY",
                    "jobs": {
                        "A": {"user_id": uid, "title": "Engineer"},
                        "B": {"user_id": "another", "title": "Manager"},
                    },
                }
            }
        )
    )
    path = "/hooks/apply/123"
    challenge = str(uuid.uuid4())
    r = client.get(path, params={"challengeCode": challenge, "applicationId": "123"})
    assert (
        r.json()["challengeResponse"] == hmac.digest(b"example-key", challenge.encode(), "sha256").hex()
    )
    assert client.get(path, params={"challengeCode": challenge, "applicationId": "456"}).is_error

    def post(job, id, valid=True):
        raw = json.dumps(
            {
                "type": "EXPORT_JOB_APPLICATION",
                "externalJobId": job,
                "jobApplicationId": id,
                "jobApplicant": "sample private applicant",
            }
        ).encode()
        sig = hmac.digest(b"example-key", b"hmacsha256=" + raw, "sha256").hex()
        return client.post(path, content=raw, headers={"X-LI-Signature": sig if valid else "wrong"})

    assert post("A", "first", False).status_code == 403
    assert post("A", "first").is_success
    assert post("A", "first").is_success
    assert post("A", "second").is_success
    assert post("B", "third").is_success
    assert post("unassigned", "fourth").status_code == 404
    assert jobs.job_counts(uid)[0]["total"] == 2 and len(jobs.job_counts(uid)) == 1
    assert "first" not in str(s.many("SELECT * FROM applications"))
    assert "sample private" not in str(s.many("SELECT * FROM applications"))
    chat.handle(uid, cid, "How many people applied?", {})
    answer = s.conversation(uid, cid)["messages"][-1]["text"]
    assert "Engineer (A) — 2" in answer and "Manager" not in answer
