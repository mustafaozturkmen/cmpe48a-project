import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import helpers as H
from helpers import INTERNAL, bearer, forge_jwt, jwt_parts, uniq


def em():
    return f"{uniq('a')}@example.com"


# ---------------- register ----------------
def test_register_ok_shape(api):
    e = em()
    r = api.post("/api/auth/register", json={"email": e, "password": "12345678", "display_name": "A"})
    assert r.status_code == 201
    b = r.json()
    assert set(b) == {"id", "email", "display_name"}
    assert isinstance(b["id"], int) and b["email"] == e and b["display_name"] == "A"


def test_register_email_lowercased(api):
    r = api.post("/api/auth/register",
                 json={"email": "MixedCase@Example.COM", "password": "12345678", "display_name": "M"})
    assert r.status_code == 201
    assert r.json()["email"] == "mixedcase@example.com"


def test_register_duplicate(api, register):
    e = em()
    assert register(e).status_code == 201
    r = register(e)
    assert r.status_code == 409 and r.json()["detail"] == "email_taken"


def test_register_duplicate_case_insensitive(api, register):
    e = em()
    assert register(e).status_code == 201
    r = register(e.upper())
    assert r.status_code == 409 and r.json()["detail"] == "email_taken"


@pytest.mark.parametrize("pw,code", [("1234567", 422), ("12345678", 201), ("x" * 128, 201), ("x" * 129, 422),
                                     ("        ", 201), ("é" * 8, 201), ("é" * 7, 422), ("", 422)])
def test_register_password_length(register, pw, code):
    assert register(password=pw).status_code == code


@pytest.mark.parametrize("n", [72, 73, 100, 128])
def test_register_long_password_no_500_and_login_works(register, login, n):
    e, pw = em(), "p" * n
    assert register(e, pw).status_code == 201
    assert login(e, pw).status_code == 200


def test_register_72byte_vs_73byte_passwords_differ_or_not_500(register, login):
    # bcrypt-style truncation must not make a wrong password equal; at minimum no 500
    e = em()
    assert register(e, "a" * 72).status_code == 201
    r = login(e, "a" * 72 + "zzzz")
    assert r.status_code in (200, 401)


@pytest.mark.parametrize("name,code", [("", 422), ("A", 201), ("x" * 40, 201), ("x" * 41, 422),
                                       ("ü" * 40, 201), ("   ", 422)])
def test_register_display_name_bounds(register, name, code):
    assert register(display_name=name).status_code == code


def test_register_display_name_stripped(register):
    r = register(display_name="  Bob  ")
    assert r.status_code == 201 and r.json()["display_name"] == "Bob"


@pytest.mark.parametrize("email", ["plain", "a@", "@b.com", "a b@c.com", "", None])
def test_register_invalid_email(api, email):
    r = api.post("/api/auth/register", json={"email": email, "password": "12345678", "display_name": "A"})
    assert r.status_code == 422


@pytest.mark.parametrize("body", [{}, {"email": "a@x.com"}, {"email": "a@x.com", "password": "12345678"},
                                  {"password": "12345678", "display_name": "A"},
                                  {"email": "a@x.com", "password": "12345678", "display_name": None},
                                  [1, 2], "str"])
def test_register_missing_fields(api, body):
    assert api.post("/api/auth/register", json=body).status_code == 422


def test_register_non_json_body(api):
    r = api.post("/api/auth/register", content=b"not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 422


def test_register_extra_fields_ignored(api):
    r = api.post("/api/auth/register", json={"email": em(), "password": "12345678",
                                             "display_name": "A", "is_admin": True})
    assert r.status_code == 201 and "is_admin" not in r.json()


def test_register_plus_and_subdomain_email(register):
    assert register("a+tag@sub.example.co.uk").status_code == 201


@pytest.mark.slow
def test_register_race_same_email(api):
    e = em()

    def go(_):
        return api.post("/api/auth/register",
                        json={"email": e, "password": "12345678", "display_name": "R"}).status_code
    with ThreadPoolExecutor(6) as ex:
        codes = list(ex.map(go, range(6)))
    assert codes.count(201) == 1 and codes.count(409) == 5, codes


# ---------------- login ----------------
def test_login_ok(register, login):
    e = em()
    register(e, "password123")
    r = login(e, "password123")
    assert r.status_code == 200
    b = r.json()
    assert set(b) == {"access_token", "token_type", "expires_in"}
    assert b["token_type"] == "bearer" and isinstance(b["access_token"], str)
    assert b["expires_in"] == 86400


def test_login_wrong_and_unknown_identical(register, login):
    e = em()
    register(e, "password123")
    a = login(e, "wrongpassword")
    b = login(em(), "password123")
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json() == {"detail": "invalid_credentials"}


def test_login_email_case_insensitive(register, login):
    e = em()
    register(e, "password123")
    assert login(e.upper(), "password123").status_code == 200


def test_login_password_case_sensitive(register, login):
    e = em()
    register(e, "password123")
    assert login(e, "PASSWORD123").status_code == 401


@pytest.mark.parametrize("body", [{}, {"email": "a@x.com"}, {"password": "x"}])
def test_login_missing_fields(api, body):
    assert api.post("/api/auth/login", json=body).status_code == 422


def test_login_empty_password(register, login):
    e = em()
    register(e)
    assert login(e, "").status_code in (401, 422)


def test_jwt_is_hs256_with_exp(make_user):
    u = make_user()
    h, p, _ = jwt_parts(u.token)
    assert h["alg"] == "HS256"
    now = time.time()
    assert now + 86400 - 600 < p["exp"] < now + 86400 + 600
    if "iat" in p:
        assert p["exp"] - p["iat"] == 86400


# ---------------- /api/me ----------------
def test_me_ok(api, make_user):
    u = make_user(display_name="Zed")
    r = api.get("/api/me", headers=u.h)
    assert r.status_code == 200
    assert r.json() == {"id": u.id, "email": u.email, "display_name": "Zed"}


def test_me_multiple_users(api, make_user):
    a, b = make_user(display_name="A"), make_user(display_name="B")
    assert api.get("/api/me", headers=a.h).json()["display_name"] == "A"
    assert api.get("/api/me", headers=b.h).json()["display_name"] == "B"


def test_me_no_header(api):
    r = api.get("/api/me")
    assert r.status_code == 401 and "detail" in r.json()


@pytest.mark.parametrize("hdr", ["{t}", "Basic xyz", "Token {t}", "Bearer abc", "Bearer a.b.c",
                                 "Bearer"])
def test_me_bad_authorization_header(api, make_user, hdr):
    u = make_user()
    r = api.get("/api/me", headers={"Authorization": hdr.format(t=u.token)})
    assert r.status_code == 401


def test_me_tampered_signature(api, make_user):
    u = make_user()
    tok = u.token
    bad = tok[:-2] + ("AA" if not tok.endswith("AA") else "BB")
    assert api.get("/api/me", headers=bearer(bad)).status_code == 401


def test_me_tampered_payload_keeps_signature(api, make_user):
    a, b = make_user(), make_user()
    ha, pa, sa = jwt_parts(a.token)
    hb, pb, sb = jwt_parts(b.token)
    # splice b's payload with a's header+signature
    parts_a, parts_b = a.token.split("."), b.token.split(".")
    spliced = ".".join([parts_a[0], parts_b[1], parts_a[2]])
    assert api.get("/api/me", headers=bearer(spliced)).status_code == 401


def test_me_alg_none(api, make_user):
    u = make_user()
    h, p, _ = jwt_parts(u.token)
    tok = forge_jwt({**h, "alg": "none"}, p, secret=None)
    assert api.get("/api/me", headers=bearer(tok)).status_code == 401


def test_me_wrong_secret(api, make_user):
    u = make_user()
    h, p, _ = jwt_parts(u.token)
    tok = forge_jwt(h, p, secret="some-other-secret")
    assert api.get("/api/me", headers=bearer(tok)).status_code == 401


def test_forged_with_right_secret_is_accepted(api, make_user):
    """Sanity check of the forging helper: re-signing an unchanged payload with JWT_SECRET works."""
    u = make_user()
    h, p, _ = jwt_parts(u.token)
    tok = forge_jwt(h, p, secret=H.JWT_SECRET)
    assert api.get("/api/me", headers=bearer(tok)).status_code == 200


@pytest.mark.parametrize("alg", ["HS384", "HS512"])
def test_me_wrong_alg_rejected(api, make_user, alg):
    u = make_user()
    h, p, _ = jwt_parts(u.token)
    tok = forge_jwt({**h, "alg": alg}, p, secret=H.JWT_SECRET, alg=alg)
    assert api.get("/api/me", headers=bearer(tok)).status_code == 401


def test_me_expired_token(api, make_user):
    u = make_user()
    h, p, _ = jwt_parts(u.token)
    p = {**p, "exp": int(time.time()) - 3600}
    p.pop("iat", None)
    tok = forge_jwt(h, p, secret=H.JWT_SECRET)
    assert api.get("/api/me", headers=bearer(tok)).status_code == 401


def test_me_token_for_nonexistent_user(api, make_user):
    u = make_user()
    h, p, _ = jwt_parts(u.token)
    claim = next((k for k, v in p.items() if str(v) == str(u.id) and k not in ("exp", "iat", "nbf")), None)
    if claim is None:
        pytest.skip("cannot locate the user-id claim in the JWT")
    p[claim] = type(p[claim])(999999991) if not isinstance(p[claim], str) else "999999991"
    tok = forge_jwt(h, p, secret=H.JWT_SECRET)
    assert api.get("/api/me", headers=bearer(tok)).status_code == 401


def test_me_nonnumeric_sub_not_500(api, make_user):
    u = make_user()
    h, p, _ = jwt_parts(u.token)
    claim = next((k for k, v in p.items() if str(v) == str(u.id) and k not in ("exp", "iat", "nbf")), None)
    if claim is None:
        pytest.skip("cannot locate the user-id claim in the JWT")
    p[claim] = "abc"
    tok = forge_jwt(h, p, secret=H.JWT_SECRET)
    r = api.get("/api/me", headers=bearer(tok))
    assert r.status_code == 401


def test_token_invalid_after_reset(api, make_user):
    u = make_user()
    assert api.get("/api/me", headers=u.h).status_code == 200
    assert api.post("/api/internal/test/reset", headers=INTERNAL).status_code == 200
    assert api.get("/api/me", headers=u.h).status_code == 401


def test_me_does_not_leak_hash(api, make_user):
    u = make_user()
    body = api.get("/api/me", headers=u.h).text
    assert "password" not in body and "hash" not in body
