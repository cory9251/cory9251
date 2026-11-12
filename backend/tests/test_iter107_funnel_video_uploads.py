# Iter107: chunked video uploads for Junk Removal + Fresh Start funnels, and admin visibility in quote-requests
import os
import random
import uuid

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}
CHUNK = 4 * 1024 * 1024


def _ip():
    return f"10.{random.randint(1, 250)}.{random.randint(1, 250)}.{random.randint(1, 250)}"


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip("admin login failed")
    return s


def _create(kind):
    h = {"X-Forwarded-For": _ip()}
    tag = uuid.uuid4().hex[:6]
    if kind == "junk":
        r = requests.post(f"{BASE_URL}/api/junk-removal/quote", headers=h, json={
            "name": f"TEST_Vid Junk {tag}", "phone": "4105550" + str(random.randint(100, 999)), "location": "21207",
            "items": ["furniture"], "volume": "few_items", "timeline": "flexible", "sms_consent": True, "website": ""})
    else:
        r = requests.post(f"{BASE_URL}/api/fresh-start/estimate", headers=h, json={
            "name": f"TEST_Vid Fresh {tag}", "phone": "4105551" + str(random.randint(100, 999)), "address": "21207",
            "services": ["deep_cleaning"], "volume": "not_sure", "timeline": "flexible", "sms_consent": True, "website": ""})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["request_id"] and d["upload_token"]
    return d, h


def _upload(api, req_id, token, data, filename, ct, h):
    base = f"{BASE_URL}/api/{api}/quote/{req_id}/upload"
    r = requests.post(f"{base}/init", headers=h, json={"token": token, "filename": filename, "size": len(data), "content_type": ct})
    assert r.status_code == 200, r.text
    up = r.json()
    total = max(1, -(-len(data) // CHUNK))
    for i in range(total):
        rc = requests.post(f"{base}/{up['upload_id']}/chunk?index={i}", headers=h,
                           data={"token": token}, files={"chunk": ("part", data[i * CHUNK:(i + 1) * CHUNK])})
        assert rc.status_code == 200, rc.text
    rr = requests.post(f"{base}/{up['upload_id']}/complete", headers=h, json={"token": token, "total_chunks": total})
    assert rr.status_code == 200, rr.text
    return up, rr.json()


@pytest.mark.parametrize("kind,api", [("junk", "junk-removal"), ("fresh", "fresh-start")])
def test_video_upload_visible_to_admin(admin, kind, api):
    d, h = _create(kind)
    data = os.urandom(6 * 1024 * 1024 + 1234)
    up, res = _upload(api, d["request_id"], d["upload_token"], data, "test.mov", "video/quicktime", h)
    assert up["kind"] == "video" and res["ok"] is True and res["kind"] == "video"
    items = admin.get(f"{BASE_URL}/api/admin/quote-requests?sort=newest").json()["items"]
    sp = admin.get(f"{BASE_URL}/api/admin/quote-requests?spam=true&sort=newest").json()["items"]
    match = [q for q in items + sp if d["request_id"] in str(q) or (q.get("videos") and any(d["request_id"] in v for v in q["videos"]))]
    assert match, "lead with video not found in admin quote-requests"
    q = match[0]
    assert len(q.get("videos") or []) == 1
    vpath = q["videos"][0]
    assert vpath.endswith(".mov")
    f = admin.get(f"{BASE_URL}/api/files/{vpath}")
    assert f.status_code == 200
    assert len(f.content) == len(data)
    # anonymous must not read files
    assert requests.get(f"{BASE_URL}/api/files/{vpath}").status_code in (401, 403)


def test_bad_token_rejected():
    d, h = _create("junk")
    r = requests.post(f"{BASE_URL}/api/junk-removal/quote/{d['request_id']}/upload/init", headers=h,
                      json={"token": "nope", "filename": "a.mp4", "size": 10, "content_type": "video/mp4"})
    assert r.status_code == 403


def test_non_media_rejected():
    d, h = _create("fresh")
    r = requests.post(f"{BASE_URL}/api/fresh-start/quote/{d['request_id']}/upload/init", headers=h,
                      json={"token": d["upload_token"], "filename": "a.exe", "size": 10, "content_type": "application/octet-stream"})
    assert r.status_code == 400


def test_missing_chunk_complete_reports_missing():
    d, h = _create("junk")
    base = f"{BASE_URL}/api/junk-removal/quote/{d['request_id']}/upload"
    up = requests.post(f"{base}/init", headers=h, json={"token": d["upload_token"], "filename": "a.mp4", "size": 9 * 1024 * 1024, "content_type": "video/mp4"}).json()
    r = requests.post(f"{base}/{up['upload_id']}/complete", headers=h, json={"token": d["upload_token"], "total_chunks": 3})
    assert r.status_code == 200 and r.json()["ok"] is False and r.json()["missing"] == [0, 1, 2]
