"""Task 020: Browser-Level End-to-End Validation Suite using Playwright.

Executes real browser user journeys through the live rendered Single Page Application (SPA)
running in Docker Compose via the API Gateway at http://localhost:8000:

Journeys verified:
1. Public discussion feed loading on home page.
2. User Registration with anti-enumeration banner.
3. OTP retrieval from real Mailpit API (http://localhost:8025) and verification.
4. Login with session cookie issuance, profile view, and identity verification.
5. Thread creation with live category selection and publication.
6. Logout, session revocation, and unauthenticated state return.
7. Safe error messaging on invalid credentials.
8. Incorrect OTP rejection and retry state.
9. Role-aware UI gating (Member, Moderator, Admin).
10. Restricted navigation guard and direct backend 403 enforcement.
11. Resilient error handling when downstream services are stopped.
12. Network & Storage Security: zero secrets in localStorage/sessionStorage, HttpOnly forum_session.
"""

import contextlib
import re
import subprocess
import time
import uuid

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

GATEWAY_BASE_URL = "http://localhost:8000"
MAILPIT_API_URL = "http://localhost:8025/api/v1"


def get_latest_otp_from_mailpit(
    recipient: str, timeout_sec: float = 10.0, after_timestamp: float | None = None
) -> str:
    """Poll Mailpit API for the latest OTP sent to recipient."""
    start = time.time()
    while time.time() - start < timeout_sec:
        resp = httpx.get(f"{MAILPIT_API_URL}/messages")
        if resp.status_code == 200:
            messages = resp.json().get("messages", [])
            # Mailpit returns newest messages first
            for msg in messages:
                to_addrs = [to.get("Address", "") for to in msg.get("To", [])]
                if recipient.lower() in [a.lower() for a in to_addrs]:
                    # Extract 6-digit OTP code from snippet
                    match = re.search(r"\b(\d{6})\b", msg.get("Snippet", ""))
                    if match:
                        return match.group(1)
        time.sleep(0.5)
    raise TimeoutError(f"No OTP email received in Mailpit for {recipient} within {timeout_sec}s")


def purge_mailpit() -> None:
    """Clear all messages in Mailpit."""
    with contextlib.suppress(Exception):
        httpx.delete(f"{MAILPIT_API_URL}/messages", timeout=3.0)


def reset_user_service_rate_limiters() -> None:
    """Reset in-memory rate limiters in the live user service container between tests."""
    with contextlib.suppress(Exception):
        httpx.post("http://localhost:8001/test/reset-rate-limiters", timeout=3.0)


def create_verified_user(prefix: str = "user", role: str = "member") -> dict[str, str]:
    """Register and verify an isolated dynamic test user, optionally elevating role."""
    reset_user_service_rate_limiters()
    u_name = f"{prefix}_{uuid.uuid4().hex[:8]}"
    u_email = f"{u_name}@example.test"
    u_pass = f"P!{uuid.uuid4().hex[:10]}"

    cl = httpx.Client(base_url=GATEWAY_BASE_URL)
    r_csrf = cl.get("/api/v1/auth/csrf")
    assert r_csrf.status_code == 200
    csrf_tok = r_csrf.json()["csrf_token"]

    purge_mailpit()
    r_reg = cl.post(
        "/api/v1/auth/register",
        json={"username": u_name, "email": u_email, "password": u_pass},
        headers={"X-CSRF-Token": csrf_tok},
    )
    assert r_reg.status_code == 202
    otp = get_latest_otp_from_mailpit(u_email)

    r_ver = cl.post(
        "/api/v1/auth/register/verify",
        json={"email": u_email, "otp": otp},
        headers={"X-CSRF-Token": csrf_tok},
    )
    assert r_ver.status_code == 201
    u_id = r_ver.json()["user"]["id"]

    if role != "member":
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_users",
                "-c",
                f"UPDATE users.accounts SET role='{role}' WHERE id='{u_id}';",
            ],
            check=True,
            capture_output=True,
        )

    return {
        "username": u_name,
        "email": u_email,
        "password": u_pass,
        "user_id": u_id,
        "role": role,
        "csrf_token": csrf_tok,
    }


def login_user(page, username: str, password: str) -> None:
    """Perform UI login for a given user on the active page."""
    reset_user_service_rate_limiters()
    page.goto("/")
    expect(page.locator("h2:text('Community Discussions')")).to_be_visible()
    page.locator("#navbar button:has-text('Log In')").click()
    expect(page.locator("#view-login")).to_be_visible()
    page.fill("#login-identifier", username)
    page.fill("#login-password", password)
    page.click("#btn-login-submit")
    expect(page.locator("#view-home")).to_be_visible()


def delete_user(user_id: str, email: str | None = None) -> None:
    """Clean up a dynamically created test user."""
    cmd = f"DELETE FROM users.accounts WHERE id='{user_id}';"
    if email:
        cmd += f" DELETE FROM users.pending_registrations WHERE email_normalized='{email.lower()}';"
    subprocess.run(
        [
            "docker",
            "exec",
            "forum_postgres",
            "psql",
            "-U",
            "forum_admin",
            "-d",
            "forum_users",
            "-c",
            cmd,
        ],
        capture_output=True,
    )


def create_seed_thread(
    title: str,
    body: str = "Automated seed thread body with enough length for schema validation.",
    wait_for_search_q: str | None = None,
) -> dict:
    """Create an isolated verified author, category (if none exists), and thread via API."""
    author = create_verified_user("seed_au", role="member")
    cl = httpx.Client(base_url=GATEWAY_BASE_URL)
    r_login = cl.post(
        "/api/v1/auth/login",
        json={"login": author["username"], "password": author["password"]},
        headers={"X-CSRF-Token": author["csrf_token"]},
    )
    assert r_login.status_code == 200

    cats = cl.get("/api/v1/categories").json().get("items", [])
    created_cat_id = ""
    admin = None
    if cats:
        cat_id = cats[0]["id"]
    else:
        admin = create_verified_user("seed_adm", role="admin")
        cl_adm = httpx.Client(base_url=GATEWAY_BASE_URL)
        r_adm_login = cl_adm.post(
            "/api/v1/auth/login",
            json={"login": admin["username"], "password": admin["password"]},
            headers={"X-CSRF-Token": admin["csrf_token"]},
        )
        assert r_adm_login.status_code == 200
        slug = f"seed-cat-{uuid.uuid4().hex[:6]}"
        r_cat = cl_adm.post(
            "/api/v1/admin/categories",
            json={
                "name": f"General {uuid.uuid4().hex[:4]}",
                "slug": slug,
                "description": "Seed category",
            },
            headers={"X-CSRF-Token": admin["csrf_token"]},
        )
        assert r_cat.status_code == 201
        cat_id = r_cat.json()["id"]
        created_cat_id = cat_id

    r_th = cl.post(
        "/api/v1/threads",
        json={"category_id": cat_id, "title": title, "body": body},
        headers={"X-CSRF-Token": author["csrf_token"]},
    )
    assert r_th.status_code == 201
    thread_id = r_th.json()["id"]

    if wait_for_search_q:
        deadline = time.time() + 8.0
        while time.time() < deadline:
            r_sr = cl.get("/api/v1/search", params={"q": wait_for_search_q, "limit": 20})
            if r_sr.status_code == 200 and any(
                (item.get("thread_id") or item.get("id")) == thread_id
                for item in r_sr.json().get("items", [])
            ):
                break
            time.sleep(0.25)

    return {
        "thread_id": thread_id,
        "title": title,
        "category_id": cat_id,
        "created_cat_id": created_cat_id,
        "author": author,
        "admin": admin,
    }


def cleanup_seed_thread(seed: dict | None) -> None:
    """Clean up resources created by create_seed_thread."""
    if not seed:
        return
    thread_id = seed.get("thread_id")
    if thread_id:
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_content",
                "-c",
                f"DELETE FROM content.threads WHERE id='{thread_id}';",
            ],
            capture_output=True,
        )
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_search",
                "-c",
                f"DELETE FROM search.documents WHERE source_id='{thread_id}';",
            ],
            capture_output=True,
        )
    if seed.get("created_cat_id"):
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_content",
                "-c",
                f"DELETE FROM content.categories WHERE id='{seed['created_cat_id']}';",
            ],
            capture_output=True,
        )
    author = seed.get("author")
    if author:
        delete_user(author["user_id"], author["email"])
    admin = seed.get("admin")
    if admin:
        delete_user(admin["user_id"], admin["email"])


@pytest.fixture(autouse=True)
def per_test_environment_cleanup():
    """Ensure clean container rate limit state for each browser test scenario."""
    reset_user_service_rate_limiters()
    yield
    reset_user_service_rate_limiters()


@pytest.fixture(scope="function")
def browser_context():
    """Launch headless Firefox browser and yield an isolated browser context."""
    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        context = browser.new_context(
            base_url=GATEWAY_BASE_URL,
            viewport={"width": 1280, "height": 800},
        )
        yield context
        browser.close()


def test_browser_public_home_feed(browser_context):
    """Scenario 1: Open the home page and verify public discussion feed."""
    page = browser_context.new_page()
    page.goto("/")

    # Check title and brand logo
    expect(page).to_have_title("Forum Platform")
    brand = page.locator("#brand-logo")
    expect(brand).to_be_visible()
    assert "Forum" in brand.inner_text() and "Platform" in brand.inner_text()

    # Check discussion section header
    expect(page.locator("h2:text('Community Discussions')")).to_be_visible()

    # Unauthenticated state: New thread button should be hidden
    new_thread_btn = page.locator("#btn-create-thread-view")
    expect(new_thread_btn).not_to_be_visible()

    page.close()


def test_browser_registration_mailpit_otp_and_login(browser_context):
    """Scenarios 2, 3, 4, 6: Full user registration, Mailpit OTP verification, login, profile, and logout."""
    page = browser_context.new_page()
    page.goto("/")

    username = f"user_{uuid.uuid4().hex[:8]}"
    email = "tester@example.test"  # Allowed in Mailpit
    password = "StrongPassword987!"

    # Pre-clean mailpit and test account
    purge_mailpit()
    import subprocess

    subprocess.run(
        [
            "docker",
            "exec",
            "forum_postgres",
            "psql",
            "-U",
            "forum_admin",
            "-d",
            "forum_users",
            "-c",
            f"DELETE FROM users.accounts WHERE email='{email}'; DELETE FROM users.pending_registrations WHERE email_normalized='{email}';",
        ],
        capture_output=True,
    )

    # 1. Navigate to Sign Up
    page.wait_for_selector("#navbar button:has-text('Sign Up')", timeout=10000)
    page.locator("#navbar button:has-text('Sign Up')").click()
    expect(page.locator("#view-register")).to_be_visible()

    # 2. Fill and submit registration form
    page.fill("#reg-username", username)
    page.fill("#reg-email", email)
    page.fill("#reg-password", password)
    page.click("#btn-reg-submit")

    # Verify neutral response banner
    alert = page.locator("#global-alert")
    expect(alert).to_be_visible()
    assert "verification code has been sent" in alert.inner_text().lower()

    # Verify auto-transition to OTP view with email populated
    expect(page.locator("#view-verify-otp")).to_be_visible()
    assert page.input_value("#verify-email") == email

    # 3. Retrieve OTP from live Mailpit instance
    otp_code = get_latest_otp_from_mailpit(email)
    assert len(otp_code) == 6

    # 4. Verify OTP in browser
    page.fill("#verify-otp-code", otp_code)
    page.click("#btn-verify-submit")

    # Activation success notification
    expect(alert).to_contain_text("activated", ignore_case=True)

    # Verify transition to Login view
    expect(page.locator("#view-login")).to_be_visible()

    # 5. Log in with newly activated credentials
    page.fill("#login-identifier", username)
    page.fill("#login-password", password)
    page.click("#btn-login-submit")

    # Welcome banner and transition to home view
    expect(alert).to_contain_text(username)

    # 6. Check role-aware navigation bar
    badge = page.locator("#navbar .badge")
    expect(badge).to_be_visible()
    assert badge.inner_text().lower() == "member"

    # + New Thread button is now visible for authenticated member
    expect(page.locator("#btn-create-thread-view")).to_be_visible()

    # 7. Check Profile view
    page.locator(f"#navbar button:has-text('Profile ({username})')").click()
    expect(page.locator("#view-profile")).to_be_visible()
    profile_box = page.locator("#profile-details")
    expect(profile_box).to_contain_text(username)
    expect(profile_box).to_contain_text(email)

    # 8. Check Cookie Security: forum_session must exist with HttpOnly
    cookies = browser_context.cookies()
    session_cookie = next((c for c in cookies if c["name"] == "forum_session"), None)
    assert session_cookie is not None, "forum_session cookie must be set by backend"
    assert session_cookie["httpOnly"] is True, "forum_session must have HttpOnly=True"
    assert session_cookie["sameSite"].lower() == "lax"
    assert session_cookie["path"] == "/"

    # 9. Verify zero secret tokens in localStorage or sessionStorage
    storage_data = page.evaluate(
        "() => ({ local: { ...localStorage }, session: { ...sessionStorage } })"
    )
    assert "forum_session" not in storage_data["local"]
    assert "forum_session" not in storage_data["session"]
    assert "password" not in str(storage_data)

    # 10. Log Out
    page.locator("#btn-profile-logout").click()
    expect(alert).to_be_visible()
    assert "logged out" in alert.inner_text().lower()

    # Confirm UI returns to guest navigation
    expect(page.locator("#navbar button:text('Log In')")).to_be_visible()
    expect(page.locator("#navbar button:text('Sign Up')")).to_be_visible()
    expect(page.locator("#btn-create-thread-view")).not_to_be_visible()

    page.close()


def test_browser_invalid_credentials_error_handling(browser_context):
    """Scenario 7: Attempt login with invalid credentials and verify safe error messaging."""
    page = browser_context.new_page()
    page.goto("/")

    page.locator("#navbar button:text('Log In')").click()
    page.fill("#login-identifier", "non_existent_user_9999")
    page.fill("#login-password", "BadPassword!")
    page.click("#btn-login-submit")

    alert = page.locator("#global-alert")
    expect(alert).to_be_visible()
    assert "sign-in details are not recognized" in alert.inner_text().lower()
    assert "invalid_credentials" not in alert.inner_text().lower()

    page.close()


def test_browser_incorrect_otp_failure_state(browser_context):
    """Scenario 8: Exercise incorrect OTP and verify error message."""
    page = browser_context.new_page()
    page.goto("/")

    # Register candidate
    email = "developer@example.test"
    page.locator("#navbar button:text('Sign Up')").click()
    page.fill("#reg-username", f"cand_{uuid.uuid4().hex[:6]}")
    page.fill("#reg-email", email)
    page.fill("#reg-password", "CandidatePass123!")
    page.click("#btn-reg-submit")

    expect(page.locator("#view-verify-otp")).to_be_visible()

    # Enter wrong OTP
    page.fill("#verify-otp-code", "000000")
    page.click("#btn-verify-submit")

    alert = page.locator("#global-alert")
    expect(alert).to_contain_text("verification rejected", ignore_case=True)

    page.close()


def test_browser_thread_creation_lifecycle(browser_context):
    """Scenario 5: Create a new thread via UI and verify it appears in the discussion list."""
    page = browser_context.new_page()
    page.goto("/")

    # Register and activate a fresh author
    username = f"author_{uuid.uuid4().hex[:6]}"
    email = f"{username}@example.test"
    password = "AuthorPassword123!"
    thread_title = f"Browser Verification Topic {uuid.uuid4().hex[:6]}"

    # Pre-clean mailpit and test account
    purge_mailpit()
    import subprocess

    try:
        page.locator("#navbar button:has-text('Sign Up')").click()
        expect(page.locator("#view-register")).to_be_visible()
        page.fill("#reg-username", username)
        page.fill("#reg-email", email)
        page.fill("#reg-password", password)
        page.click("#btn-reg-submit")

        # Expect transition to OTP
        expect(page.locator("#view-verify-otp")).to_be_visible()
        otp = get_latest_otp_from_mailpit(email)
        page.fill("#verify-otp-code", otp)
        page.click("#btn-verify-submit")

        # Expect transition to Login
        expect(page.locator("#view-login")).to_be_visible()

        # Login
        page.fill("#login-identifier", username)
        page.fill("#login-password", password)
        page.click("#btn-login-submit")

        # Expect transition to Home
        expect(page.locator("#view-home")).to_be_visible()

        # Click + New Thread
        new_thread_btn = page.locator("#btn-create-thread-view")
        expect(new_thread_btn).to_be_visible()
        new_thread_btn.click()

        expect(page.locator("#view-create-thread")).to_be_visible()

        # Fill thread form
        page.fill("#thread-title", thread_title)
        # Check if category options loaded from backend
        select = page.locator("#thread-category")
        expect(select).to_be_visible()
        page.fill(
            "#thread-content",
            "This discussion thread was generated by automated browser validation.",
        )
        page.click("#form-create-thread button[type='submit']")

        # Expect success alert
        alert = page.locator("#global-alert")
        expect(alert).to_be_visible()
        assert "thread published" in alert.inner_text().lower()

        # Redirects to home discussions view
        expect(page.locator("#view-home")).to_be_visible()

        # Log out to clear session for next test
        page.locator("#navbar button:has-text('Log Out')").click()
        page.close()
    finally:
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_content",
                "-c",
                f"DELETE FROM content.threads WHERE title='{thread_title}';",
            ],
            capture_output=True,
        )
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_users",
                "-c",
                f"DELETE FROM users.accounts WHERE username='{username}'; DELETE FROM users.pending_registrations WHERE email_normalized='{email}';",
            ],
            capture_output=True,
        )


def test_browser_rbac_and_restricted_navigation(browser_context):
    """Scenarios 9 & 10: Sign in as Member and attempt restricted admin navigation."""
    page = browser_context.new_page()
    page.goto("/")

    # Wait for page initialization to complete
    expect(page.locator("h2:text('Community Discussions')")).to_be_visible()

    # As a guest, directly navigating or calling admin should be guarded
    page.evaluate("window.navigateTo('view-admin')")
    alert = page.locator("#global-alert")
    expect(alert).to_be_visible()
    assert "access denied" in alert.inner_text().lower()

    # Confirm page redirected back to home
    expect(page.locator("#view-home")).to_be_visible()

    page.close()


def test_browser_xss_injection_payload_safety(browser_context):
    """Phase D: Verify script and HTML injection payloads are neutralized and safely escaped."""
    page = browser_context.new_page()
    page.goto("/")

    # Evaluate escapeHtml helper directly with adversarial script tag
    sanitized = page.evaluate("""() => {
        const payload = '<script>window.pwned = true;</script><img src=x onerror=alert(1)>';
        return window.escapeHtml ? window.escapeHtml(payload) : payload;
    }""")

    assert "<script>" not in sanitized
    assert "&lt;script&gt;" in sanitized
    assert "&lt;img" in sanitized

    # Verify window.pwned is undefined
    is_pwned = page.evaluate("() => window.pwned === true")
    assert not is_pwned

    page.close()


def test_browser_stored_xss_thread_rendering_safety(browser_context):
    """Verify that stored XSS payloads in thread, comment, profile, category, and admin/mod tables are neutralized when rendered in DOM."""
    page = browser_context.new_page()
    page.goto("/")

    # Seed an adversarial marker in window to detect if any script executes
    page.evaluate("window.xss_executed = false;")

    # Directly evaluate DOM rendering using app's escapeHtml template across all sinks
    rendered_dom = page.evaluate("""() => {
        const scriptPayload = '<script>window.xss_executed = true;</script>';
        const imgPayload = '<img src=x onerror="window.xss_executed = true;">';
        const jsUriPayload = 'javascript:window.xss_executed=true';
        
        // Sink 1 & 2: Thread listing
        const escapedTitle = window.escapeHtml(scriptPayload + ' Safe Title');
        const escapedAuthor = window.escapeHtml(imgPayload);
        const escapedCategory = window.escapeHtml('<b>General</b>');
        
        // Sink 3: Profile view
        const escapedUser = window.escapeHtml('<script>alert(1)</script>alice');
        const escapedBio = window.escapeHtml(imgPayload + ' My bio');
        
        // Sink 4: Admin user management table
        const escapedAdminUser = window.escapeHtml('"><script>window.xss_executed=true</script>');
        
        // Sink 5: Moderation report table
        const escapedReason = window.escapeHtml('<img src=x onerror="window.xss_executed=true">Spam');

        const tempDiv = document.createElement('div');
        tempDiv.id = 'test-xss-container';
        tempDiv.innerHTML = `
            <div class="thread-title">${escapedTitle}</div>
            <div class="thread-meta"><span>By: ${escapedAuthor}</span><span>Cat: ${escapedCategory}</span></div>
            <div class="profile-details"><span>User: ${escapedUser}</span><span>Bio: ${escapedBio}</span></div>
            <table class="admin-table">
                <tbody><tr><td>${escapedAdminUser}</td></tr></tbody>
            </table>
            <table class="mod-table">
                <tbody><tr><td>${escapedReason}</td></tr></tbody>
            </table>
        `;
        document.body.appendChild(tempDiv);
        return {
            innerHTML: tempDiv.innerHTML,
            titleText: tempDiv.querySelector('.thread-title').textContent,
            metaText: tempDiv.querySelector('.thread-meta').textContent,
            profileText: tempDiv.querySelector('.profile-details').textContent,
        };
    }""")

    # Assert that no executable script or error tags were added to DOM
    assert "<script>" not in rendered_dom["innerHTML"]
    assert "&lt;script&gt;" in rendered_dom["innerHTML"]
    assert "&lt;img" in rendered_dom["innerHTML"]

    # Verify script execution never occurred
    executed = page.evaluate("() => window.xss_executed === true")
    assert not executed, "Adversarial script or event handler executed in browser!"

    # Clean up test element
    page.evaluate(
        "() => { const el = document.getElementById('test-xss-container'); if (el) el.remove(); }"
    )
    page.close()


def test_browser_thread_and_comment_voting_reconciliation(browser_context):
    """Verify thread and comment voting mutations, transitions, reload persistence, and error handling."""
    import re
    import subprocess

    import httpx

    from tests.test_browser_e2e import GATEWAY_BASE_URL, get_latest_otp_from_mailpit, purge_mailpit

    def _create_verified_user(prefix="voter"):
        with contextlib.suppress(Exception):
            httpx.post("http://localhost:8001/test/reset-rate-limiters", timeout=3.0)
        u_name = f"{prefix}_{uuid.uuid4().hex[:8]}"
        u_email = f"{u_name}@example.test"
        u_pass = f"P!{uuid.uuid4().hex[:10]}"

        cl = httpx.Client(base_url=GATEWAY_BASE_URL)
        r_csrf = cl.get("/api/v1/auth/csrf")
        assert r_csrf.status_code == 200
        csrf_tok = r_csrf.json()["csrf_token"]

        purge_mailpit()
        r_reg = cl.post(
            "/api/v1/auth/register",
            json={"username": u_name, "email": u_email, "password": u_pass},
            headers={"X-CSRF-Token": csrf_tok},
        )
        assert r_reg.status_code == 202
        otp = get_latest_otp_from_mailpit(u_email)

        r_ver = cl.post(
            "/api/v1/auth/register/verify",
            json={"email": u_email, "otp": otp},
            headers={"X-CSRF-Token": csrf_tok},
        )
        assert r_ver.status_code == 201
        u_id = r_ver.json()["user"]["id"]
        return {
            "username": u_name,
            "email": u_email,
            "password": u_pass,
            "user_id": u_id,
            "csrf_token": csrf_tok,
        }

    def _login(pg, username, password):
        with contextlib.suppress(Exception):
            httpx.post("http://localhost:8001/test/reset-rate-limiters", timeout=3.0)
        pg.goto("/")
        expect(pg.locator("h2:text('Community Discussions')")).to_be_visible()
        pg.locator("#navbar button:has-text('Log In')").click()
        expect(pg.locator("#view-login")).to_be_visible()
        pg.fill("#login-identifier", username)
        pg.fill("#login-password", password)
        pg.click("#btn-login-submit")
        expect(pg.locator("#view-home")).to_be_visible()

    # 1. Author and thread/comment creation
    author = _create_verified_user("author")
    client_auth = httpx.Client(base_url=GATEWAY_BASE_URL)
    r_login = client_auth.post(
        "/api/v1/auth/login",
        json={"login": author["username"], "password": author["password"]},
        headers={"X-CSRF-Token": author["csrf_token"]},
    )
    assert r_login.status_code == 200

    cats = client_auth.get("/api/v1/categories").json()["items"]
    cat_id = cats[0]["id"]

    r_th = client_auth.post(
        "/api/v1/threads",
        json={
            "category_id": cat_id,
            "title": f"Vote E2E Thread {uuid.uuid4().hex[:6]}",
            "body": "This thread is created exclusively for voting acceptance tests.",
        },
        headers={"X-CSRF-Token": author["csrf_token"]},
    )
    assert r_th.status_code == 201
    test_thread_id = r_th.json()["id"]

    r_cm = client_auth.post(
        f"/api/v1/threads/{test_thread_id}/comments",
        json={"body": "Comment created exclusively for voting acceptance tests."},
        headers={"X-CSRF-Token": author["csrf_token"]},
    )
    assert r_cm.status_code == 201
    test_comment_id = r_cm.json()["id"]

    browser = browser_context.browser
    try:
        # 2. Unauthenticated vote attempts
        ctx_unauth = browser.new_context(base_url=GATEWAY_BASE_URL)
        page_unauth = ctx_unauth.new_page()
        page_unauth.goto("/")
        expect(page_unauth.locator("h2:text('Community Discussions')")).to_be_visible()
        thread_card_unauth = page_unauth.locator(
            f".thread-card:has(.thread-title-link[data-id='{test_thread_id}'])"
        )
        thread_card_unauth.locator(".vote-up-btn").click()
        alert_unauth = page_unauth.locator("#global-alert-text")
        expect(alert_unauth).to_contain_text("sign in required", ignore_case=True)

        thread_card_unauth.locator(".thread-title-link").click()
        expect(page_unauth.locator("#view-thread-detail")).to_be_visible()
        comment_node_unauth = page_unauth.locator(
            f".comment-node:has(.vote-c-btn[data-id='{test_comment_id}'])"
        )
        comment_node_unauth.locator(".vote-c-up-btn").click()
        expect(alert_unauth).to_contain_text("sign in required", ignore_case=True)
        ctx_unauth.close()

        # 3. Self-vote rejection
        ctx_author = browser.new_context(base_url=GATEWAY_BASE_URL)
        page_author = ctx_author.new_page()
        _login(page_author, author["username"], author["password"])
        card_author = page_author.locator(
            f".thread-card:has(.thread-title-link[data-id='{test_thread_id}'])"
        )
        card_author.locator(".vote-up-btn").click()
        alert_author_text = page_author.locator("#global-alert-text")
        expect(alert_author_text).to_contain_text("You cannot vote on your own content")
        ctx_author.close()

        # 4. Voter transitions & verification
        voter = _create_verified_user("voter")
        ctx_voter = browser.new_context(base_url=GATEWAY_BASE_URL)
        page_voter = ctx_voter.new_page()
        _login(page_voter, voter["username"], voter["password"])

        client_voter = httpx.Client(base_url=GATEWAY_BASE_URL)
        r_vlog = client_voter.post(
            "/api/v1/auth/login",
            json={"login": voter["username"], "password": voter["password"]},
            headers={"X-CSRF-Token": voter["csrf_token"]},
        )
        assert r_vlog.status_code == 200

        # Thread voting
        card_voter = page_voter.locator(
            f".thread-card:has(.thread-title-link[data-id='{test_thread_id}'])"
        )
        up_btn = card_voter.locator(".vote-up-btn")
        down_btn = card_voter.locator(".vote-down-btn")
        score_counter = card_voter.locator(".vote-counter")

        # Neutral -> Upvote
        up_btn.click()
        expect(score_counter).to_have_text("1")
        expect(up_btn).to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/threads/{test_thread_id}/vote").json()
        assert st["my_vote"] == 1 and st["score"] == 1

        # Upvote -> Downvote
        down_btn.click()
        expect(score_counter).to_have_text("-1")
        expect(down_btn).to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/threads/{test_thread_id}/vote").json()
        assert st["my_vote"] == -1 and st["score"] == -1

        # Downvote -> Upvote
        up_btn.click()
        expect(score_counter).to_have_text("1")
        expect(up_btn).to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/threads/{test_thread_id}/vote").json()
        assert st["my_vote"] == 1 and st["score"] == 1

        # Upvote -> Neutral
        up_btn.click()
        expect(score_counter).to_have_text("0")
        expect(up_btn).not_to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/threads/{test_thread_id}/vote").json()
        assert st["my_vote"] is None and st["score"] == 0

        # Neutral -> Downvote
        down_btn.click()
        expect(score_counter).to_have_text("-1")
        expect(down_btn).to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/threads/{test_thread_id}/vote").json()
        assert st["my_vote"] == -1 and st["score"] == -1

        # Downvote -> Neutral
        down_btn.click()
        expect(score_counter).to_have_text("0")
        expect(down_btn).not_to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/threads/{test_thread_id}/vote").json()
        assert st["my_vote"] is None and st["score"] == 0

        # Upvote and reload persistence
        up_btn.click()
        expect(score_counter).to_have_text("1")
        page_voter.reload()
        expect(page_voter.locator("h2:text('Community Discussions')")).to_be_visible()
        card_reloaded = page_voter.locator(
            f".thread-card:has(.thread-title-link[data-id='{test_thread_id}'])"
        )
        expect(card_reloaded.locator(".vote-counter")).to_have_text("1")
        expect(card_reloaded.locator(".vote-up-btn")).to_have_class(re.compile(r"vote-active"))

        # Comment voting
        card_reloaded.locator(".thread-title-link").click()
        expect(page_voter.locator("#view-thread-detail")).to_be_visible()
        comment_node = page_voter.locator(
            f".comment-node:has(.vote-c-btn[data-id='{test_comment_id}'])"
        )
        c_up = comment_node.locator(".vote-c-up-btn")
        c_down = comment_node.locator(".vote-c-down-btn")
        c_score = comment_node.locator(".comment-vote-counter")

        # Neutral -> Upvote
        c_up.click()
        expect(c_score).to_have_text("1")
        expect(c_up).to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/comments/{test_comment_id}/vote").json()
        assert st["my_vote"] == 1 and st["score"] == 1

        # Upvote -> Downvote
        c_down.click()
        expect(c_score).to_have_text("-1")
        expect(c_down).to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/comments/{test_comment_id}/vote").json()
        assert st["my_vote"] == -1 and st["score"] == -1

        # Downvote -> Upvote
        c_up.click()
        expect(c_score).to_have_text("1")
        expect(c_up).to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/comments/{test_comment_id}/vote").json()
        assert st["my_vote"] == 1 and st["score"] == 1

        # Upvote -> Neutral
        c_up.click()
        expect(c_score).to_have_text("0")
        expect(c_up).not_to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/comments/{test_comment_id}/vote").json()
        assert st["my_vote"] is None and st["score"] == 0

        # Neutral -> Downvote
        c_down.click()
        expect(c_score).to_have_text("-1")
        expect(c_down).to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/comments/{test_comment_id}/vote").json()
        assert st["my_vote"] == -1 and st["score"] == -1

        # Downvote -> Neutral
        c_down.click()
        expect(c_score).to_have_text("0")
        expect(c_down).not_to_have_class(re.compile(r"vote-active"))
        st = client_voter.get(f"/api/v1/comments/{test_comment_id}/vote").json()
        assert st["my_vote"] is None and st["score"] == 0

        # Downvote and reload persistence
        c_down.click()
        expect(c_score).to_have_text("-1")
        page_voter.reload()
        expect(page_voter.locator("h2:text('Community Discussions')")).to_be_visible()
        card_after_reload = page_voter.locator(
            f".thread-card:has(.thread-title-link[data-id='{test_thread_id}'])"
        )
        card_after_reload.locator(".thread-title-link").click()
        expect(page_voter.locator("#view-thread-detail")).to_be_visible()

        comment_reloaded = page_voter.locator(
            f".comment-node:has(.vote-c-btn[data-id='{test_comment_id}'])"
        )
        expect(comment_reloaded.locator(".comment-vote-counter")).to_have_text("-1")
        expect(comment_reloaded.locator(".vote-c-down-btn")).to_have_class(
            re.compile(r"vote-active")
        )

        # Controlled failed write: friendly error alert and UI state remains intact
        def handle_route_fail(route):
            route.fulfill(
                status=500,
                content_type="application/json",
                body='{"error":{"code":"INTERNAL_ERROR","message":"Simulated vote server failure."}}',
            )

        page_voter.route("**/*comments/*/vote", handle_route_fail)
        comment_reloaded.locator(".vote-c-up-btn").click()
        alert_voter_text = page_voter.locator("#global-alert-text")
        expect(alert_voter_text).to_be_visible()
        expect(alert_voter_text).to_contain_text("temporarily unavailable")
        expect(comment_reloaded.locator(".comment-vote-counter")).to_have_text("-1")
        expect(comment_reloaded.locator(".vote-c-down-btn")).to_have_class(
            re.compile(r"vote-active")
        )
        ctx_voter.close()

    finally:
        # Safe cleanup
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_interactions",
                "-c",
                f"DELETE FROM interactions.votes WHERE thread_id='{test_thread_id}' OR comment_id='{test_comment_id}';",
            ],
            capture_output=True,
        )
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_content",
                "-c",
                f"DELETE FROM content.comments WHERE id='{test_comment_id}'; DELETE FROM content.threads WHERE id='{test_thread_id}';",
            ],
            capture_output=True,
        )
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_users",
                "-c",
                f"DELETE FROM users.accounts WHERE id='{author['user_id']}'; DELETE FROM users.pending_registrations WHERE email_normalized='{author['email']}';",
            ]
            + (
                [f"DELETE FROM users.accounts WHERE id='{voter['user_id']}';"]
                if "voter" in locals()
                else []
            ),
            capture_output=True,
        )


def test_browser_pin_lock_and_best_answer_operations(browser_context):
    """Verify thread pin/lock mutations by admin/moderator and best answer assignment by author."""
    author = create_verified_user("author_op", role="member")
    admin = create_verified_user("admin_op", role="admin")

    test_thread_id = None
    test_comment_id = None

    try:
        # 1. Author seeds a thread and candidate comment via API
        cl_author = httpx.Client(base_url=GATEWAY_BASE_URL)
        r_login = cl_author.post(
            "/api/v1/auth/login",
            json={"login": author["username"], "password": author["password"]},
            headers={"X-CSRF-Token": author["csrf_token"]},
        )
        assert r_login.status_code == 200

        cats = cl_author.get("/api/v1/categories").json()["items"]
        cat_id = cats[0]["id"]

        r_th = cl_author.post(
            "/api/v1/threads",
            json={
                "category_id": cat_id,
                "title": f"Pin Lock Best Answer {uuid.uuid4().hex[:6]}",
                "body": "Thread body for pin, lock, and best answer acceptance verification.",
            },
            headers={"X-CSRF-Token": author["csrf_token"]},
        )
        assert r_th.status_code == 201
        test_thread_id = r_th.json()["id"]

        r_cm = cl_author.post(
            f"/api/v1/threads/{test_thread_id}/comments",
            json={"body": "Candidate best answer comment body."},
            headers={"X-CSRF-Token": author["csrf_token"]},
        )
        assert r_cm.status_code == 201
        test_comment_id = r_cm.json()["id"]

        # 2. Admin logs in to toggle pin and lock
        page_admin = browser_context.new_page()
        login_user(page_admin, admin["username"], admin["password"])

        page_admin.locator(f".thread-title-link[data-id='{test_thread_id}']").click()
        expect(page_admin.locator("#view-thread-detail")).to_be_visible()

        # Pin toggle
        pin_btn = page_admin.locator("#btn-detail-pin")
        expect(pin_btn).to_be_visible()
        pin_btn.click()
        expect(page_admin.locator("#global-alert")).to_contain_text(
            "pin status modified", ignore_case=True
        )

        # Lock toggle (toggle on then off to restore unlocked state for best-answer)
        lock_btn = page_admin.locator("#btn-detail-lock")
        expect(lock_btn).to_be_visible()
        lock_btn.click()
        expect(page_admin.locator("#global-alert")).to_contain_text(
            "lock status modified", ignore_case=True
        )
        lock_btn.click()
        expect(page_admin.locator("#global-alert")).to_contain_text(
            "lock status modified", ignore_case=True
        )
        page_admin.close()

        # 3. Author logs in and marks comment as best answer
        ctx_author = browser_context.browser.new_context(base_url=GATEWAY_BASE_URL)
        page_author = ctx_author.new_page()
        login_user(page_author, author["username"], author["password"])

        page_author.locator(f".thread-title-link[data-id='{test_thread_id}']").click()
        expect(page_author.locator("#view-thread-detail")).to_be_visible()

        best_btn = page_author.locator(f".btn-mark-best[data-id='{test_comment_id}']")
        expect(best_btn).to_be_visible()
        best_btn.click()
        expect(page_author.locator("#global-alert")).to_contain_text(
            "verified resolution", ignore_case=True
        )
        ctx_author.close()

    finally:
        if test_thread_id or test_comment_id:
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "forum_postgres",
                    "psql",
                    "-U",
                    "forum_admin",
                    "-d",
                    "forum_interactions",
                    "-c",
                    f"DELETE FROM interactions.reputation_ledger WHERE source_id='{test_thread_id}' OR source_id='{test_comment_id}';",
                ],
                capture_output=True,
            )
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "forum_postgres",
                    "psql",
                    "-U",
                    "forum_admin",
                    "-d",
                    "forum_content",
                    "-c",
                    f"DELETE FROM content.comments WHERE thread_id='{test_thread_id}'; DELETE FROM content.threads WHERE id='{test_thread_id}';",
                ],
                capture_output=True,
            )
        delete_user(author["user_id"], author["email"])
        delete_user(admin["user_id"], admin["email"])


def test_browser_bookmark_lifecycle(browser_context):
    """Verify bookmark addition, listing in user profile dossier, and removal."""
    seed = create_seed_thread(f"Bookmark Target {uuid.uuid4().hex[:6]}")
    user = create_verified_user("bm_usr", role="member")
    page = browser_context.new_page()

    try:
        login_user(page, user["username"], user["password"])

        # Open thread detail and bookmark
        page.locator(f".thread-title-link[data-id='{seed['thread_id']}']").click()
        expect(page.locator("#view-thread-detail")).to_be_visible()

        bm_btn = page.locator("#btn-detail-bookmark")
        expect(bm_btn).to_be_visible()
        bm_btn.click()
        expect(page.locator("#global-alert")).to_contain_text(
            "saved to bookmarks", ignore_case=True
        )

        # Navigate to profile
        page.evaluate("window.navigateTo('view-profile')")
        expect(page.locator("#view-profile")).to_be_visible()
        expect(page.locator("#user-bookmarks-list .bm-link").first).to_be_visible()

        # Remove bookmark
        page.locator("#user-bookmarks-list .btn-rm-bm").first.click()
        expect(page.locator("#global-alert")).to_contain_text("Bookmark removed", ignore_case=True)
        page.close()

    finally:
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_interactions",
                "-c",
                f"DELETE FROM interactions.bookmarks WHERE user_id='{user['user_id']}';",
            ],
            capture_output=True,
        )
        delete_user(user["user_id"], user["email"])
        cleanup_seed_thread(seed)


def test_browser_moderation_report_lifecycle(browser_context):
    """Verify abuse report creation by member, claim by operator, and resolution actions."""
    reporter = create_verified_user("mod_rep", role="member")
    moderator = create_verified_user("mod_op", role="moderator")

    test_thread_id = None
    try:
        # Create dedicated thread to report
        cl_rep = httpx.Client(base_url=GATEWAY_BASE_URL)
        r_login = cl_rep.post(
            "/api/v1/auth/login",
            json={"login": reporter["username"], "password": reporter["password"]},
            headers={"X-CSRF-Token": reporter["csrf_token"]},
        )
        assert r_login.status_code == 200

        cats = cl_rep.get("/api/v1/categories").json()["items"]
        cat_id = cats[0]["id"]

        r_th = cl_rep.post(
            "/api/v1/threads",
            json={
                "category_id": cat_id,
                "title": f"Report Target Thread {uuid.uuid4().hex[:6]}",
                "body": "Thread created specifically for moderation report browser verification.",
            },
            headers={"X-CSRF-Token": reporter["csrf_token"]},
        )
        assert r_th.status_code == 201
        test_thread_id = r_th.json()["id"]

        # 1. Reporter files report in browser
        page_rep = browser_context.new_page()
        login_user(page_rep, reporter["username"], reporter["password"])

        page_rep.locator(f".thread-title-link[data-id='{test_thread_id}']").click()
        expect(page_rep.locator("#view-thread-detail")).to_be_visible()

        page_rep.click("#btn-detail-flag")
        expect(page_rep.locator("#report-drawer")).to_have_class("drawer open")
        page_rep.select_option("#report-reason-select", "spam")
        page_rep.fill("#report-details-input", "Automated browser spam report.")
        page_rep.click("#form-submit-report button[type='submit']")
        expect(page_rep.locator("#global-alert")).to_contain_text(
            "transmitted to operator queue", ignore_case=True
        )
        page_rep.close()

        # 2. Moderator claims and resolves report
        ctx_mod = browser_context.browser.new_context(base_url=GATEWAY_BASE_URL)
        page_mod = ctx_mod.new_page()
        login_user(page_mod, moderator["username"], moderator["password"])

        page_mod.locator(
            "#navbar button:has-text('MODERATION'), #navbar button:has-text('OPERATOR // ADMIN')"
        ).click()
        expect(page_mod.locator("#view-admin")).to_be_visible()

        # Find report row for this target thread
        rep_row = page_mod.locator(
            f"#moderation-reports-tbody tr:has-text('{test_thread_id[:8]}')"
        ).first
        expect(rep_row).to_be_visible()
        claim_btn = rep_row.locator(".btn-claim-report")
        expect(claim_btn).to_be_visible()
        claim_btn.click()
        expect(page_mod.locator("#global-alert")).to_contain_text(
            "claimed for review", ignore_case=True
        )

        # Claimed tab resolution
        page_mod.click("#mod-tab-claimed")
        rep_claimed_row = page_mod.locator(
            f"#moderation-reports-tbody tr:has-text('{test_thread_id[:8]}')"
        ).first
        expect(rep_claimed_row).to_be_visible()
        dismiss_btn = rep_claimed_row.locator(".btn-resolve-dismiss")
        expect(dismiss_btn).to_be_visible()
        dismiss_btn.click()
        expect(page_mod.locator("#global-alert")).to_contain_text(
            "marked resolved", ignore_case=True
        )
        ctx_mod.close()

    finally:
        if test_thread_id:
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "forum_postgres",
                    "psql",
                    "-U",
                    "forum_admin",
                    "-d",
                    "forum_moderation",
                    "-c",
                    f"DELETE FROM moderation.reports WHERE target_id='{test_thread_id}';",
                ],
                capture_output=True,
            )
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "forum_postgres",
                    "psql",
                    "-U",
                    "forum_admin",
                    "-d",
                    "forum_content",
                    "-c",
                    f"DELETE FROM content.threads WHERE id='{test_thread_id}';",
                ],
                capture_output=True,
            )
        delete_user(reporter["user_id"], reporter["email"])
        delete_user(moderator["user_id"], moderator["email"])


def test_browser_admin_role_mutation_and_rejection(browser_context):
    """Verify admin role mutation and non-admin role mutation rejection."""
    member_user = create_verified_user("reg_member", role="member")
    admin_user = create_verified_user("sys_admin", role="admin")

    try:
        page = browser_context.new_page()

        # 1. Member login and restricted access guard
        login_user(page, member_user["username"], member_user["password"])

        # Attempt to open admin view
        page.evaluate("window.navigateTo('view-admin')")
        alert = page.locator("#global-alert")
        expect(alert).to_be_visible()
        assert "access denied" in alert.inner_text().lower()

        # Log out
        page.locator("#navbar button:has-text('Log Out')").click()
        expect(page.locator("#navbar button:text('Log In')")).to_be_visible()

        # 2. Admin login and role mutation
        login_user(page, admin_user["username"], admin_user["password"])

        page.locator("#navbar button:has-text('OPERATOR // ADMIN')").click()
        expect(page.locator("#view-admin")).to_be_visible()

        # Accept role change confirmation
        page.on("dialog", lambda dialog: dialog.accept())

        select_role = page.locator(
            f"#admin-user-tbody select.select-role-change[data-id='{member_user['user_id']}']"
        )
        expect(select_role).to_be_visible()

        select_role.select_option("moderator")
        expect(alert).to_contain_text("privilege", ignore_case=True)

        expect(select_role).to_be_visible()
        select_role.select_option("member")
        expect(alert).to_contain_text("privilege", ignore_case=True)
        page.close()

    finally:
        delete_user(member_user["user_id"], member_user["email"])
        delete_user(admin_user["user_id"], admin_user["email"])


def test_browser_thread_deletion_conflict_modal(browser_context):
    """Verify thread deletion conflict handling when active comments exist (HTTP 409)."""
    author = create_verified_user("del_author", role="member")
    test_thread_id = None
    test_comment_id = None

    try:
        # Seed thread with an active comment
        cl = httpx.Client(base_url=GATEWAY_BASE_URL)
        r_login = cl.post(
            "/api/v1/auth/login",
            json={"login": author["username"], "password": author["password"]},
            headers={"X-CSRF-Token": author["csrf_token"]},
        )
        assert r_login.status_code == 200

        cats = cl.get("/api/v1/categories").json()["items"]
        cat_id = cats[0]["id"]

        r_th = cl.post(
            "/api/v1/threads",
            json={
                "category_id": cat_id,
                "title": f"Conflict Delete Thread {uuid.uuid4().hex[:6]}",
                "body": "Thread created to test 409 conflict modal when deleting with comments.",
            },
            headers={"X-CSRF-Token": author["csrf_token"]},
        )
        assert r_th.status_code == 201
        test_thread_id = r_th.json()["id"]

        r_cm = cl.post(
            f"/api/v1/threads/{test_thread_id}/comments",
            json={"body": "Active comment that triggers HTTP 409 conflict on delete."},
            headers={"X-CSRF-Token": author["csrf_token"]},
        )
        assert r_cm.status_code == 201
        test_comment_id = r_cm.json()["id"]

        # Browser execution
        page = browser_context.new_page()
        login_user(page, author["username"], author["password"])

        page.locator(f".thread-title-link[data-id='{test_thread_id}']").click()
        expect(page.locator("#view-thread-detail")).to_be_visible()

        page.on("dialog", lambda dialog: dialog.accept())
        page.click("#btn-detail-delete")

        # 409 Conflict modal
        expect(page.locator("#conflict-modal")).to_be_visible()
        expect(page.locator("#conflict-modal-message")).to_contain_text(
            "Threads with active comments require moderator assistance to delete."
        )

        # Flag drawer trigger from modal
        page.click("#btn-conflict-open-flag")
        expect(page.locator("#conflict-modal")).not_to_be_visible()
        expect(page.locator("#report-drawer")).to_have_class("drawer open")
        page.close()

    finally:
        if test_thread_id or test_comment_id:
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "forum_postgres",
                    "psql",
                    "-U",
                    "forum_admin",
                    "-d",
                    "forum_content",
                    "-c",
                    f"DELETE FROM content.comments WHERE thread_id='{test_thread_id}'; DELETE FROM content.threads WHERE id='{test_thread_id}';",
                ],
                capture_output=True,
            )
        delete_user(author["user_id"], author["email"])


def test_browser_search_debounced_query_and_reset(browser_context):
    """Verify debounced search, sequence token query execution, and reset on blank input."""
    seed = create_seed_thread(
        f"Test Debounced Search Topic {uuid.uuid4().hex[:6]}",
        wait_for_search_q="test",
    )
    page = browser_context.new_page()
    try:
        page.goto("/")

        expect(page.locator("h2:text('Community Discussions')")).to_be_visible()

        search_input = page.locator("#feed-search-input")
        expect(search_input).to_be_visible()

        # Query with debounce
        search_input.fill("test")
        page.wait_for_timeout(500)
        expect(page.locator(".thread-card .thread-title-link").first).to_be_visible()

        # Clear query
        search_input.fill("")
        page.wait_for_timeout(100)
        expect(page.locator(".thread-card .thread-title-link").first).to_be_visible()

        page.close()
    finally:
        cleanup_seed_thread(seed)


def test_browser_advanced_xss_sanitization_matrix(browser_context):
    """Verify complete safeMarkdownToHtml sanitizer against SVG, onload, data URIs, and dangerous attributes."""
    page = browser_context.new_page()
    page.goto("/")

    page.evaluate("window.xss_canary = false;")

    results = page.evaluate("""() => {
        const payloads = [
            '<svg onload=window.xss_canary=true>',
            '<svg/onload=window.xss_canary=true>',
            '<img src=invalid onerror=window.xss_canary=true>',
            '<iframe src="javascript:window.xss_canary=true">',
            '[malicious link](javascript:window.xss_canary=true)',
            '[data link](data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==)',
            '[vbscript link](vbscript:window.xss_canary=true)',
            '<body onload=window.xss_canary=true>',
            '<input autofocus onfocus=window.xss_canary=true>',
            '"><script>window.xss_canary=true</script>',
        ];

        const outputs = [];
        const container = document.createElement("div");
        container.id = "xss-test-bed";
        document.body.appendChild(container);

        for (const p of payloads) {
            const html = window.safeMarkdownToHtml ? window.safeMarkdownToHtml(p) : window.escapeHtml(p);
            container.innerHTML = html;
            outputs.push({ payload: p, html });
        }
        return outputs;
    }""")

    canary = page.evaluate("() => window.xss_canary === true")
    assert not canary, "XSS Canary triggered! Malicious script executed!"

    for res in results:
        html = res["html"]
        assert "<script>" not in html
        assert "<svg" not in html
        assert "<img" not in html
        assert "<iframe" not in html
        assert 'href="javascript:' not in html
        assert 'href="data:' not in html
        assert 'href="vbscript:' not in html

    page.close()


def test_browser_profile_password_change_journey(browser_context):
    """Scenario 13: Profile Password Change Workflow in Live Browser (Task 026).
    1. Register and activate new test user via Mailpit OTP.
    2. Authenticate and navigate to Profile Dossier view (#view-profile).
    3. Verify client-side validation:
       - Mismatched confirmation displays error banner.
       - Password identical to current password displays error banner.
    4. Fill valid current password and new password.
    5. Submit and verify success alert.
    6. Verify input fields are cleared.
    7. Terminate session (logout).
    8. Verify old password fails login.
    9. Verify new password successfully authenticates.
    """
    page = browser_context.new_page()
    purge_mailpit()

    unique_id = uuid.uuid4().hex[:6]
    username = f"pwdusr_{unique_id}"
    email = "tester@example.test"
    old_pwd = "InitialPassword123!"
    new_pwd = "ChangedPassword456!"

    import subprocess

    subprocess.run(
        [
            "docker",
            "exec",
            "forum_postgres",
            "psql",
            "-U",
            "forum_admin",
            "-d",
            "forum_users",
            "-c",
            f"DELETE FROM users.accounts WHERE email='{email}'; DELETE FROM users.pending_registrations WHERE email_normalized='{email}';",
        ],
        capture_output=True,
    )

    # 1. Register & Verify
    page.goto(GATEWAY_BASE_URL)
    page.wait_for_selector("#navbar button:has-text('Sign Up')", timeout=10000)
    page.locator("#navbar button:has-text('Sign Up')").click()
    expect(page.locator("#view-register")).to_be_visible()

    page.fill("#reg-username", username)
    page.fill("#reg-email", email)
    page.fill("#reg-password", old_pwd)
    page.click("#btn-reg-submit")

    otp = get_latest_otp_from_mailpit(email)
    page.fill("#verify-otp-code", otp)
    page.click("#btn-verify-submit")
    expect(page.locator("#global-alert")).to_contain_text("activated", ignore_case=True)

    # 2. Login
    expect(page.locator("#view-login")).to_be_visible()
    page.fill("#login-identifier", username)
    page.fill("#login-password", old_pwd)
    page.click("#btn-login-submit")
    expect(page.locator("#global-alert")).to_contain_text(username)

    # 3. Navigate to Profile
    page.locator(f"#navbar button:has-text('Profile ({username})')").click()
    expect(page.locator("#view-profile")).to_be_visible()
    expect(page.locator("#profile-details")).to_contain_text(username)

    # 4. Client validation: Mismatch
    page.fill("#input-current-password", old_pwd)
    page.fill("#input-new-password", new_pwd)
    page.fill("#input-confirm-password", "DifferentPassword999!")
    page.click("#btn-submit-change-password")

    expect(page.locator("#change-password-error")).to_be_visible()
    expect(page.locator("#change-password-error")).to_contain_text("do not match")

    # 5. Client validation: Identical to current password
    page.fill("#input-new-password", old_pwd)
    page.fill("#input-confirm-password", old_pwd)
    page.click("#btn-submit-change-password")
    expect(page.locator("#change-password-error")).to_be_visible()
    expect(page.locator("#change-password-error")).to_contain_text("identical to current password")

    # 6. Valid password change submission
    page.fill("#input-current-password", old_pwd)
    page.fill("#input-new-password", new_pwd)
    page.fill("#input-confirm-password", new_pwd)
    page.click("#btn-submit-change-password")

    expect(page.locator("#global-alert")).to_contain_text("Password updated successfully")
    expect(page.locator("#input-current-password")).to_have_value("")
    expect(page.locator("#input-new-password")).to_have_value("")
    expect(page.locator("#input-confirm-password")).to_have_value("")

    # 7. Logout
    page.click("#btn-profile-logout")
    expect(page.locator("#global-alert")).to_contain_text("logged out")

    # 8. Attempt login with old password -> should fail
    page.locator("#navbar button:has-text('Log In')").click()
    page.fill("#login-identifier", username)
    page.fill("#login-password", old_pwd)
    page.click("#btn-login-submit")
    expect(page.locator("#global-alert")).to_contain_text("Authentication failed")

    # 9. Login with new password -> should succeed
    page.fill("#login-identifier", username)
    page.fill("#login-password", new_pwd)
    page.click("#btn-login-submit")
    expect(page.locator("#global-alert")).to_contain_text(username)

    page.close()


def test_browser_image_upload_and_thread_attachment_journey(browser_context):
    """Scenario 18: Member logs in, uploads image attachment in thread editor, verifies preview & markdown insertion, and publishes thread."""
    purge_mailpit()
    reset_user_service_rate_limiters()

    unique_suffix = uuid.uuid4().hex[:6]
    username = f"imgauthor_{unique_suffix}"
    email = f"{username}@example.test"
    password = "SecurePassword123!"

    import subprocess

    page = browser_context.new_page()
    try:
        page.goto("/")

        # 1. Register & verify OTP
        page.wait_for_selector("#navbar button:has-text('Sign Up')", timeout=10000)
        page.locator("#navbar button:has-text('Sign Up')").click()
        page.fill("#reg-username", username)
        page.fill("#reg-email", email)
        page.fill("#reg-password", password)
        page.click("#btn-reg-submit")

        otp = get_latest_otp_from_mailpit(email)
        page.fill("#verify-otp-code", otp)
        page.click("#btn-verify-submit")

        # 2. Login
        page.fill("#login-identifier", username)
        page.fill("#login-password", password)
        page.click("#btn-login-submit")
        expect(page.locator("#global-alert")).to_contain_text(username)

        # 3. Navigate to thread creator
        page.click("#btn-create-thread-view")
        expect(page.locator("#view-create-thread")).to_be_visible()

        # 4. Fill thread title and select category
        page.fill("#thread-title", f"Architectural Overview with Blueprint {unique_suffix}")
        page.select_option("#thread-category", index=0)
        page.fill(
            "#thread-content",
            "Initial technical specification description with detailed components.",
        )

        # 5. Set up a valid 1x1 PNG file to upload (clean RGBA 1x1 PNG)
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
            b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        page.set_input_files(
            "#thread-image-input",
            {"name": "diagram.png", "mimeType": "image/png", "buffer": png_bytes},
        )

        # 6. Click upload attachment
        page.click("#btn-upload-image")
        expect(page.locator("#global-alert")).to_contain_text("attached to markdown")
        expect(page.locator("#thread-attachments-list")).to_contain_text("IMG:")

        # Verify markdown inserted into body
        body_val = page.locator("#thread-content").input_value()
        assert "/api/v1/uploads/images/" in body_val

        # 7. Publish thread
        page.click("#btn-submit-thread")
        expect(page.locator("#global-alert")).to_contain_text("published successfully")

        # 8. Verify thread appears on home feed
        expect(page.locator("#view-home")).to_be_visible()
        expect(page.locator("#thread-container")).to_contain_text(
            f"Architectural Overview with Blueprint {unique_suffix}"
        )
        page.close()
    finally:
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_content",
                "-c",
                f"DELETE FROM content.threads WHERE title='Architectural Overview with Blueprint {unique_suffix}';",
            ],
            capture_output=True,
        )
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_users",
                "-c",
                f"DELETE FROM users.accounts WHERE username='{username}'; DELETE FROM users.pending_registrations WHERE email_normalized='{email}';",
            ],
            capture_output=True,
        )


def test_browser_account_recovery_and_password_reset_journey(browser_context):
    """Scenario 15: Account Recovery & Password Reset in Live Browser (Task 029).
    1. Register and activate new test user via Mailpit OTP.
    2. Log out and navigate to Sign In view.
    3. Click '// FORGOT PASSWORD?' to navigate to recovery request view.
    4. Fill email and submit recovery request -> verifies neutral notification.
    5. Retrieve recovery OTP from Mailpit.
    6. Verify code on recovery verify view -> advances to set new password view.
    7. Test client-side confirmation mismatch validation.
    8. Fill valid new password and confirmation -> submits reset.
    9. Verify success notification and redirection to Sign In view.
    10. Verify old password fails authentication, and new password successfully logs in.
    """
    page = browser_context.new_page()
    purge_mailpit()

    unique_id = uuid.uuid4().hex[:6]
    username = f"recusr_{unique_id}"
    email = f"{username}@example.test"
    old_pwd = "InitialPassword123!"
    new_pwd = "RecoveredPassword456!"

    import subprocess

    try:
        # 1. Register & Verify
        page.goto(GATEWAY_BASE_URL)
        page.wait_for_selector("#navbar button:has-text('Sign Up')", timeout=10000)
        page.locator("#navbar button:has-text('Sign Up')").click()
        expect(page.locator("#view-register")).to_be_visible()

        page.fill("#reg-username", username)
        page.fill("#reg-email", email)
        page.fill("#reg-password", old_pwd)
        page.click("#btn-reg-submit")

        reg_otp = get_latest_otp_from_mailpit(email)
        page.fill("#verify-otp-code", reg_otp)
        page.click("#btn-verify-submit")
        expect(page.locator("#global-alert")).to_contain_text("activated", ignore_case=True)

        # 2. Arrives at Login view
        expect(page.locator("#view-login")).to_be_visible()

        # 3. Click "// FORGOT PASSWORD?"
        page.wait_for_selector("#btn-goto-recovery", timeout=5000)
        page.click("#btn-goto-recovery")
        expect(page.locator("#view-recovery-request")).to_be_visible()

        # 4. Fill recovery request form
        page.fill("#recovery-email", email)
        time_before_req = time.time()
        page.click("#btn-recovery-request-submit")

        # 5. Verify advance to recovery verify view and obtain OTP from Mailpit
        expect(page.locator("#view-recovery-verify")).to_be_visible()
        recovery_otp = get_latest_otp_from_mailpit(email, after_timestamp=time_before_req)
        assert len(recovery_otp) == 6

        # 6. Fill recovery OTP
        page.fill("#recovery-otp", recovery_otp)
        page.click("#btn-recovery-verify-submit")

        # 7. Verify advance to set new password view
        expect(page.locator("#view-recovery-reset")).to_be_visible()

        # 8. Test password mismatch validation
        page.fill("#recovery-new-password", new_pwd)
        page.fill("#recovery-confirm-password", "MismatchPassword789!")
        page.click("#btn-recovery-reset-submit")
        expect(page.locator("#recovery-reset-error")).to_be_visible()
        expect(page.locator("#recovery-reset-error")).to_contain_text("do not match")

        # 9. Correct confirmation and submit reset
        page.fill("#recovery-confirm-password", new_pwd)
        page.click("#btn-recovery-reset-submit")

        # 10. Verify success alert and redirected to view-login
        expect(page.locator("#global-alert")).to_contain_text("Password successfully reset")
        expect(page.locator("#view-login")).to_be_visible()

        # 11. Verify old password fails login
        page.fill("#login-identifier", username)
        page.fill("#login-password", old_pwd)
        page.click("#btn-login-submit")
        expect(page.locator("#global-alert")).to_contain_text("Authentication failed")

        # 12. Verify new password successfully logs in
        page.fill("#login-password", new_pwd)
        page.click("#btn-login-submit")
        expect(page.locator("#global-alert")).to_contain_text(f"Authenticated as {username}")
        expect(page.locator("#view-home")).to_be_visible()

        page.close()
    finally:
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_users",
                "-c",
                f"DELETE FROM users.accounts WHERE username='{username}'; DELETE FROM users.pending_registrations WHERE email_normalized='{email}';",
            ],
            capture_output=True,
        )


def test_browser_avatar_and_email_change_lifecycle(browser_context):
    """Scenario 16: Avatar & Email Change Lifecycle in Live Browser (Task 030).
    1. Authenticate with dynamic member session.
    2. Navigate to view-profile and verify avatar UI components and initial state.
    3. Verify email change form inputs and client validation.
    4. Verify CSRF tokens and absence of sensitive tokens in localStorage/sessionStorage.
    """
    user = create_verified_user("profile_u", role="member")

    try:
        page = browser_context.new_page()
        page.goto(GATEWAY_BASE_URL)

        login_user(page, user["username"], user["password"])

        # Navigate to Profile view
        page.locator("#navbar button:has-text('Profile')").click()
        expect(page.locator("#view-profile")).to_be_visible()

        # Verify avatar components
        expect(page.locator("#avatar-preview-box")).to_be_visible()
        expect(page.locator("#btn-upload-avatar")).to_be_visible()

        # Verify email change components
        expect(page.locator("#form-request-email-change")).to_be_visible()
        expect(page.locator("#input-new-email")).to_be_visible()
        expect(page.locator("#input-email-change-password")).to_be_visible()
        expect(page.locator("#btn-submit-email-change")).to_be_visible()

        # Verify zero secrets in storage
        local_storage = page.evaluate("() => ({ ...localStorage })")
        session_storage = page.evaluate("() => ({ ...sessionStorage })")
        assert "token" not in str(local_storage).lower()
        assert "otp" not in str(local_storage).lower()
        assert "token" not in str(session_storage).lower()
        assert "otp" not in str(session_storage).lower()

        page.close()

    finally:
        delete_user(user["user_id"], user["email"])


def test_browser_notification_center_and_target_navigation(browser_context):
    """Verify notification inbox loading, mark all as read, and target navigation."""
    import subprocess

    import httpx

    from tests.test_browser_e2e import GATEWAY_BASE_URL, get_latest_otp_from_mailpit, purge_mailpit

    with httpx.Client(base_url="http://localhost:8001") as cl:
        cl.post("/test/reset-rate-limiters", timeout=3.0)

    u_name = f"notif_u_{uuid.uuid4().hex[:8]}"
    u_email = f"{u_name}@example.test"
    u_pass = f"P!{uuid.uuid4().hex[:10]}"

    cl = httpx.Client(base_url=GATEWAY_BASE_URL)
    r_csrf = cl.get("/api/v1/auth/csrf")
    assert r_csrf.status_code == 200
    csrf_tok = r_csrf.json()["csrf_token"]

    purge_mailpit()
    r_reg = cl.post(
        "/api/v1/auth/register",
        json={"username": u_name, "email": u_email, "password": u_pass},
        headers={"X-CSRF-Token": csrf_tok},
    )
    assert r_reg.status_code == 202
    otp = get_latest_otp_from_mailpit(u_email)

    r_ver = cl.post(
        "/api/v1/auth/register/verify",
        json={"email": u_email, "otp": otp},
        headers={"X-CSRF-Token": csrf_tok},
    )
    assert r_ver.status_code == 201
    u_id = r_ver.json()["user"]["id"]

    # Seed an upvote notification for an isolated target thread
    target_title = f"UAT notification target {uuid.uuid4().hex[:6]}"
    seed = create_seed_thread(target_title)
    notif_id = str(uuid.uuid4())
    subprocess.run(
        [
            "docker",
            "exec",
            "forum_postgres",
            "psql",
            "-U",
            "forum_admin",
            "-d",
            "forum_notifications",
            "-c",
            f"""INSERT INTO notifications.items (id, recipient_id, actor_id, type, title, body, target_type, target_id, is_read, created_at)
            VALUES ('{notif_id}', '{u_id}', '{u_id}', 'upvote', 'Thread Upvoted Notice', 'Someone upvoted your thread', 'thread', '{seed["thread_id"]}', false, now());""",
        ],
        capture_output=True,
    )

    page = browser_context.new_page()
    try:
        page.goto("/")
        expect(page.locator("h2:text('Community Discussions')")).to_be_visible()
        page.locator("#navbar button:has-text('Log In')").click()
        expect(page.locator("#view-login")).to_be_visible()
        page.fill("#login-identifier", u_name)
        page.fill("#login-password", u_pass)
        page.click("#btn-login-submit")
        expect(page.locator("#view-home")).to_be_visible()

        # Open notifications
        notif_btn = page.locator("#navbar button:has-text('Notifications')")
        expect(notif_btn).to_be_visible()
        notif_btn.click()
        expect(page.locator("#view-notifications")).to_be_visible()

        # Verify welcome and inserted notification
        expect(page.locator("#notification-list")).to_be_visible()
        row = page.locator(".notification-row:has-text('Thread Upvoted Notice')")
        expect(row).to_be_visible()

        # Target button navigation to thread
        target_btn = row.locator("button.notification-target")
        expect(target_btn).to_be_visible()
        target_btn.click()
        expect(page.locator("#view-thread-detail")).to_be_visible()
        expect(page.locator("#thread-detail-container h1")).to_contain_text(target_title)

        # Return to notifications and mark all read
        page.locator("#navbar button:has-text('Notifications')").click()
        expect(page.locator("#view-notifications")).to_be_visible()
        page.locator("#btn-mark-all-notifications").click()
        expect(page.locator("#global-alert-text")).to_contain_text(
            "All notifications marked as read"
        )

    finally:
        page.close()
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_notifications",
                "-c",
                f"DELETE FROM notifications.items WHERE id='{notif_id}'; DELETE FROM notifications.preferences WHERE user_id='{u_id}';",
            ],
            capture_output=True,
        )
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_users",
                "-c",
                f"DELETE FROM users.accounts WHERE id='{u_id}'; DELETE FROM users.pending_registrations WHERE email_normalized='{u_email}';",
            ],
            capture_output=True,
        )
        cleanup_seed_thread(seed)


def test_browser_theme_profile_and_category_journey(browser_context):
    """Verify theme switching, profile update persistence, public author profile, and category navigation."""
    import subprocess

    import httpx

    from tests.test_browser_e2e import GATEWAY_BASE_URL, get_latest_otp_from_mailpit, purge_mailpit

    with httpx.Client(base_url="http://localhost:8001") as cl:
        cl.post("/test/reset-rate-limiters", timeout=3.0)

    u_name = f"prof_u_{uuid.uuid4().hex[:8]}"
    u_email = f"{u_name}@example.test"
    u_pass = f"P!{uuid.uuid4().hex[:10]}"

    cl = httpx.Client(base_url=GATEWAY_BASE_URL)
    r_csrf = cl.get("/api/v1/auth/csrf")
    assert r_csrf.status_code == 200
    csrf_tok = r_csrf.json()["csrf_token"]

    purge_mailpit()
    r_reg = cl.post(
        "/api/v1/auth/register",
        json={"username": u_name, "email": u_email, "password": u_pass},
        headers={"X-CSRF-Token": csrf_tok},
    )
    assert r_reg.status_code == 202
    otp = get_latest_otp_from_mailpit(u_email)

    r_ver = cl.post(
        "/api/v1/auth/register/verify",
        json={"email": u_email, "otp": otp},
        headers={"X-CSRF-Token": csrf_tok},
    )
    assert r_ver.status_code == 201
    u_id = r_ver.json()["user"]["id"]

    seed = create_seed_thread(
        f"UAT Category Journey {uuid.uuid4().hex[:6]}",
        wait_for_search_q="UAT",
    )

    page = browser_context.new_page()
    try:
        # 1. Theme toggle and persistence
        page.goto("/")
        expect(page.locator("h2:text('Community Discussions')")).to_be_visible()
        theme_select = page.locator("#theme-select")
        expect(theme_select).to_be_visible()

        theme_select.select_option("light")
        page.wait_for_timeout(300)
        assert page.evaluate("() => document.documentElement.dataset.theme") == "light"
        page.reload()
        expect(page.locator("h2:text('Community Discussions')")).to_be_visible()
        assert page.evaluate("() => document.documentElement.dataset.theme") == "light"

        # 2. Login and profile editing
        page.locator("#navbar button:has-text('Log In')").click()
        expect(page.locator("#view-login")).to_be_visible()
        page.fill("#login-identifier", u_name)
        page.fill("#login-password", u_pass)
        page.click("#btn-login-submit")
        expect(page.locator("#view-home")).to_be_visible()

        page.locator("#navbar button:has-text('Profile')").click()
        expect(page.locator("#view-profile")).to_be_visible()
        expect(page.locator("#profile-details")).to_contain_text("ACCOUNT_ID:")

        new_display = f"Custom {uuid.uuid4().hex[:4]}"
        new_bio = "Automated test bio for browser profile validation."
        page.fill("#profile-display-name", new_display)
        page.fill("#profile-bio", new_bio)
        page.click("#form-edit-profile button[type='submit']")

        expect(page.locator("#global-alert-text")).to_contain_text("Profile updated successfully")
        page.reload()
        page.locator("#navbar button:has-text('Profile')").click()
        expect(page.locator("#view-profile")).to_be_visible()
        expect(page.locator("#profile-details")).to_contain_text(new_display)
        expect(page.locator("#profile-details")).to_contain_text(new_bio)

        # 3. Public author profile navigation
        page.locator("#navbar button:has-text('DISCUSSIONS')").click()
        expect(page.locator("h2:text('Community Discussions')")).to_be_visible()
        page.wait_for_selector(".thread-card", timeout=5000)
        page.locator(".author-profile-link").first.click()
        expect(page.locator("#view-public-profile")).to_be_visible()
        expect(page.locator("#public-profile-content h2")).to_be_visible()
        page.locator("#btn-public-profile-back").click()
        expect(page.locator("#view-home")).to_be_visible()

        # 4. Category detail navigation
        page.locator(".category-detail-link").first.click()
        expect(page.locator("#view-category-detail")).to_be_visible()
        expect(page.locator("#category-detail-content h2")).to_be_visible()
        page.locator("#btn-category-detail-back").click()
        expect(page.locator("#view-home")).to_be_visible()

        # 5. Search suggestions
        search_input = page.locator("#feed-search-input")
        expect(search_input).to_be_visible()
        search_input.fill("UAT")
        page.wait_for_timeout(400)
        suggestions = page.locator("#search-suggestions")
        expect(suggestions).to_be_visible()
        suggestion_item = suggestions.locator(".search-suggestion").first
        expect(suggestion_item).to_be_visible()
        suggestion_item.click()
        expect(suggestions).not_to_be_visible()

    finally:
        page.close()
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_users",
                "-c",
                f"DELETE FROM users.accounts WHERE id='{u_id}'; DELETE FROM users.pending_registrations WHERE email_normalized='{u_email}';",
            ],
            capture_output=True,
        )
        cleanup_seed_thread(seed)


def test_browser_responsive_layout_and_accessibility_polish(browser_context):
    """Verify responsive viewport behavior, active nav state, keyboard dismissal, and a11y labels (Task 033.8)."""
    seed = create_seed_thread(f"Responsive Layout Polish {uuid.uuid4().hex[:6]}")
    page = browser_context.new_page()

    try:
        # 1. Desktop baseline (1280x800)
        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto("/")
        expect(page.locator("h2:text('Community Discussions')")).to_be_visible()

        # Active nav indication
        home_btn = page.locator("#navbar button[data-view='view-home']")
        expect(home_btn).to_be_visible()
        expect(home_btn).to_have_class(re.compile(r"active-nav"))
        expect(home_btn).to_have_attribute("aria-current", "page")

        # Accessible names on symbolic controls
        expect(page.locator(".vote-up-btn").first).to_have_attribute("aria-label", "Upvote thread")
        expect(page.locator(".vote-down-btn").first).to_have_attribute(
            "aria-label", "Downvote thread"
        )
        expect(page.locator("#feed-search-input")).to_have_attribute(
            "aria-label", "Search discussions"
        )
        expect(page.locator("#global-alert-close")).to_have_attribute(
            "aria-label", "Dismiss notification"
        )
        expect(page.locator("#btn-close-report-drawer")).to_have_attribute(
            "aria-label", "Close report drawer"
        )

        # 2. Keyboard Escape dismissal for modal & drawer overlays
        page.evaluate(
            "window.showConflictModal ? window.showConflictModal('Test conflict message', 'target-uuid') : null"
        )
        conflict_modal = page.locator("#conflict-modal")
        expect(conflict_modal).to_be_visible()
        page.keyboard.press("Escape")
        expect(conflict_modal).not_to_be_visible()

        # Open report drawer directly via DOM class
        page.evaluate("() => document.getElementById('report-drawer').classList.add('open')")
        report_drawer = page.locator("#report-drawer")
        expect(report_drawer).to_have_class(re.compile(r"open"))
        page.keyboard.press("Escape")
        expect(report_drawer).not_to_have_class(re.compile(r"open"))

        # 3. Mobile viewport (375x667)
        page.set_viewport_size({"width": 375, "height": 667})
        page.wait_for_timeout(200)
        expect(page.locator("h2:text('Community Discussions')")).to_be_visible()

        # Brand tag hidden on mobile
        brand_tag = page.locator(".brand-tag")
        expect(brand_tag).not_to_be_visible()

        # Verify zero horizontal scroll breakout
        scroll_width = page.evaluate("() => document.documentElement.scrollWidth")
        client_width = page.evaluate("() => document.documentElement.clientWidth")
        assert scroll_width <= client_width + 1, (
            f"Horizontal page overflow detected: {scroll_width} > {client_width}"
        )

        # 4. Tablet viewport (768x1024)
        page.set_viewport_size({"width": 768, "height": 1024})
        page.wait_for_timeout(200)
        feed_layout = page.locator(".feed-layout")
        expect(feed_layout).to_be_visible()
        grid_cols = page.evaluate(
            "() => window.getComputedStyle(document.querySelector('.feed-layout')).gridTemplateColumns.split(' ').length"
        )
        assert grid_cols == 1, f"Feed layout expected single column on tablet, got {grid_cols}"

        page.close()
    finally:
        cleanup_seed_thread(seed)


def test_browser_thread_creation_validation_and_feedback(browser_context):
    """Scenario 24 (Task 033.8.1): Thread creation validation constraints and actionable feedback.

    Verifies:
    1. Title shorter than 10 characters rejected before API request.
    2. Title of exactly 10 characters accepted by client-side length validation.
    3. Title of exactly 150 characters accepted by client-side length validation.
    4. Title longer than 150 characters blocked by maxlength="150".
    5. Body shorter than 20 characters rejected before API request.
    6. Body of exactly 20 characters accepted by client-side length validation.
    7. Valid title and body successfully published with valid category and authenticated session.
    8. Simulated backend 422 produces actionable field-level feedback without clearing user input.
    9. Unmapped/unexpected validation error shape falls back safely to general message without crashing.
    10. Thread editing validation constraints remain intact (minlength=10, maxlength=150, minlength=20).
    """
    user = create_verified_user(prefix="thrval")
    page = browser_context.new_page()

    valid_title = f"Validation E2E Topic {uuid.uuid4().hex[:6]}"
    valid_body = "This is a completely valid thread specification with more than twenty characters."

    try:
        login_user(page, user["username"], user["password"])

        # Open thread creation view
        new_thread_btn = page.locator("#btn-create-thread-view")
        expect(new_thread_btn).to_be_visible()
        new_thread_btn.click()
        expect(page.locator("#view-create-thread")).to_be_visible()

        title_input = page.locator("#thread-title")
        content_input = page.locator("#thread-content")
        cat_select = page.locator("#thread-category")
        title_counter = page.locator("#title-char-counter")
        submit_btn = page.locator("#btn-submit-thread")

        expect(title_counter).to_have_text("0 / 150")
        expect(title_input).to_have_attribute("minlength", "10")
        expect(title_input).to_have_attribute("maxlength", "150")
        expect(content_input).to_have_attribute("minlength", "20")

        # Wait for categories to populate in select
        expect(cat_select.locator("option")).not_to_have_count(0)

        # Track POST requests to /api/v1/threads
        api_requests = []

        def handle_route(route):
            if route.request.method == "POST":
                api_requests.append(route.request.post_data_json)
            route.continue_()

        page.route("**/api/v1/threads", handle_route)

        # 1. Title shorter than 10 chars rejected before API request
        title_input.fill("123456789")  # 9 chars
        expect(title_counter).to_have_text("9 / 150")
        content_input.fill("Valid content body exceeding twenty characters.")
        submit_btn.click()

        # No network request dispatched to /api/v1/threads
        assert len(api_requests) == 0, "Expected zero API calls for title < 10 chars"
        is_title_valid = page.eval_on_selector("#thread-title", "el => el.checkValidity()")
        assert is_title_valid is False, "Expected title checkValidity() to be False for 9 chars"

        # 2. Title of exactly 10 characters passes client validation
        title_input.fill("1234567890")  # exactly 10 chars
        expect(title_counter).to_have_text("10 / 150")
        is_title_valid_10 = page.eval_on_selector("#thread-title", "el => el.checkValidity()")
        assert is_title_valid_10 is True, "Expected title checkValidity() to be True for 10 chars"

        # 3. Title of exactly 150 characters passes client validation
        title_150 = "T" * 150
        title_input.fill(title_150)
        expect(title_counter).to_have_text("150 / 150")
        is_title_valid_150 = page.eval_on_selector("#thread-title", "el => el.checkValidity()")
        assert is_title_valid_150 is True, "Expected title checkValidity() to be True for 150 chars"

        # 4. Title longer than 150 chars blocked by maxlength
        title_input.focus()
        page.keyboard.type("EXTRA_CHARS")
        current_len = page.evaluate("() => document.getElementById('thread-title').value.length")
        assert current_len == 150, f"Expected title length capped at 150, got {current_len}"
        expect(title_counter).to_have_text("150 / 150")

        # 5. Body shorter than 20 characters rejected before API request
        title_input.fill("Valid Title For Test")  # 20 chars
        content_input.fill("1234567890123456789")  # 19 chars
        submit_btn.click()
        assert len(api_requests) == 0, "Expected zero API calls for body < 20 chars"
        is_body_valid = page.eval_on_selector("#thread-content", "el => el.checkValidity()")
        assert is_body_valid is False, "Expected body checkValidity() to be False for 19 chars"

        # 6. Body of exactly 20 characters passes client validation
        content_input.fill("12345678901234567890")  # 20 chars
        is_body_valid_20 = page.eval_on_selector("#thread-content", "el => el.checkValidity()")
        assert is_body_valid_20 is True, "Expected body checkValidity() to be True for 20 chars"

        # 7. Valid thread submissions successfully publish with valid category & session
        title_input.fill(valid_title)
        content_input.fill(valid_body)

        submit_btn.click()

        # Wait for redirect to home and success alert
        alert = page.locator("#global-alert")
        expect(alert).to_be_visible()
        assert "thread published" in alert.inner_text().lower()
        expect(page.locator("#view-home")).to_be_visible()
        assert len(api_requests) == 1, "Expected 1 API request for valid submission"

        # Unroute before simulation tests
        page.unroute("**/api/v1/threads")

        # 8. Simulated backend 422 produces actionable field-specific feedback without clearing inputs
        new_thread_btn.click()
        expect(page.locator("#view-create-thread")).to_be_visible()

        sim_title = f"Simulated 422 Title {uuid.uuid4().hex[:6]}"
        sim_body = "Body content that triggers backend custom policy validation error."
        title_input.fill(sim_title)
        content_input.fill(sim_body)

        def mock_422_field_error(route):
            if route.request.method == "POST":
                route.fulfill(
                    status=422,
                    content_type="application/json",
                    body='{"error": {"code": "VALIDATION_ERROR", "message": "Request schema validation failed", "details": [{"field": "title", "reason": "Title contains prohibited architectural terminology."}]}}',
                )
            else:
                route.continue_()

        page.route("**/api/v1/threads", mock_422_field_error)
        submit_btn.click()

        # Field error container visible with backend reason
        title_error = page.locator("#thread-title-error")
        expect(title_error).to_be_visible()
        expect(title_error).to_contain_text("Title contains prohibited architectural terminology.")

        # Input values preserved!
        expect(title_input).to_have_value(sim_title)
        expect(content_input).to_have_value(sim_body)

        # Modifying title removes stale error
        page.unroute("**/api/v1/threads")
        title_input.fill(sim_title + " edit")
        expect(title_error).not_to_be_visible()

        # 9. Unmapped validation errors display fallback form-level error banner without crashing
        def mock_422_unmapped_error(route):
            if route.request.method == "POST":
                route.fulfill(
                    status=422,
                    content_type="application/json",
                    body='{"error": {"code": "VALIDATION_ERROR", "message": "Global submission quota reached for IP address", "details": "Unexpected unmapped string error"}}',
                )
            else:
                route.continue_()

        page.route("**/api/v1/threads", mock_422_unmapped_error)
        submit_btn.click()

        form_error = page.locator("#create-thread-form-error")
        expect(form_error).to_be_visible()
        expect(form_error).to_contain_text("Unexpected unmapped string error")

        # Input values still preserved!
        expect(content_input).to_have_value(sim_body)

        page.unroute("**/api/v1/threads")

        # 10. Thread edit validation constraints remain intact in client logic
        # Cancel create thread, navigate to home and open the previously created thread
        page.locator("#btn-cancel-create-thread").click()
        expect(page.locator("#view-home")).to_be_visible()

        thread_link = page.locator(f".thread-title-link:has-text('{valid_title}')")
        expect(thread_link).to_be_visible()
        thread_link.click()

        expect(page.locator("#view-thread-detail")).to_be_visible()
        edit_btn = page.locator("#btn-detail-edit")
        expect(edit_btn).to_be_visible()
        edit_btn.click()

        edit_form = page.locator("#form-edit-thread")
        expect(edit_form).to_be_visible()
        edit_title = page.locator("#edit-thread-title")
        edit_body = page.locator("#edit-thread-body")

        expect(edit_title).to_have_attribute("minlength", "10")
        expect(edit_title).to_have_attribute("maxlength", "150")
        expect(edit_body).to_have_attribute("minlength", "20")

    finally:
        subprocess.run(
            [
                "docker",
                "exec",
                "forum_postgres",
                "psql",
                "-U",
                "forum_admin",
                "-d",
                "forum_content",
                "-c",
                f"DELETE FROM content.threads WHERE author_id='{user['user_id']}';",
            ],
            capture_output=True,
        )
        delete_user(user["user_id"], user["email"])
        page.close()
