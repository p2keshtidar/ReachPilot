import csv
import io

from reachpilot.models import Contact, Message
from reachpilot.send.channels import EmailChannel, export_call_list, safe_cell
from reachpilot.send.policy import UWG_REASON, advice, check_send, decide_channel


def msg(status="draft", channel="email"):
    return Message(organisation_id=1, channel=channel, subject="s", body="b", status=status)


def email(basis="none"):
    return Contact(organisation_id=1, kind="email", value="info@x.example", legal_basis=basis)


def test_sales_without_consent_blocked():
    ok, reason = check_send("sales", msg("approved"), email("none"), batch_approved=True)
    assert not ok and reason == UWG_REASON and "§ 7 UWG" in reason


def test_sales_with_consent_and_approval_allowed():
    assert check_send("sales", msg("approved"), email("consent"), False) == (True, None)
    assert check_send("sales", msg("approved"), email("existing_customer"), False) == (True, None)


def test_sales_consent_but_not_individually_approved():
    ok, reason = check_send("sales", msg("draft"), email("consent"), batch_approved=True)
    assert not ok and reason == "Nicht freigegeben"


def test_inquiry_request_allowed_when_approved():
    assert check_send("inquiry", msg("approved"), email("inquiry_request"), False) == (True, None)
    assert check_send("inquiry", msg("approved"), email("none"), False)[0] is False


def test_job_batch_approval():
    assert check_send("job_application", msg("draft"), email("job_posting"), batch_approved=True) == (True, None)
    assert check_send("job_application", msg("draft"), email("job_posting"), batch_approved=False) == (False, "Nicht freigegeben")


def test_no_email_contact_blocked():
    ok, reason = check_send("job_application", msg("approved"), None, True)
    assert not ok and reason == "Keine E-Mail-Adresse"


def test_non_email_channel_never_auto_sent():
    ok, reason = check_send("job_application", msg("approved", channel="call"), email(), True)
    assert not ok and "selbst" in reason


def phone():
    return Contact(organisation_id=1, kind="phone", value="069 1")


def form():
    return Contact(organisation_id=1, kind="form", value="https://x.example/kontakt")


def test_decide_channel():
    assert decide_channel("job_application", [email("job_posting")]) == "email"
    assert decide_channel("job_application", [form()]) == "form"
    assert decide_channel("sales", [email("none"), phone(), form()]) == "letter"  # everything else needs consent
    assert decide_channel("sales", [email("consent"), phone()]) == "email"
    assert decide_channel("sales", [email("none")]) == "letter"
    assert decide_channel("inquiry", [email("none"), form()]) == "form"
    assert decide_channel("inquiry", [email("none"), phone()]) == "call"
    assert decide_channel("inquiry", [email("inquiry_request"), phone()]) == "email"


def test_every_channel_that_needs_consent_says_so():
    for channel in ("email", "form", "linkedin"):
        german, english = advice("sales", "company", channel)
        assert "Einwilligung" in german and "consent" in english
    assert "konkreter Grund" in advice("sales", "company", "call")[0] and "C-528/25" in advice("sales", "company", "call")[1]
    assert advice("inquiry", "person", "email") == ("", "") and "Werbung" in advice("inquiry", "company", "email")[0]
    assert "LinkedIn" in UWG_REASON  # messages there count as electronic mail too


class FakeSMTP:
    sent = []

    def __init__(self, *a, **k):
        self.logged_in = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        pass

    def login(self, user, pw):
        self.logged_in = user

    def send_message(self, m):
        FakeSMTP.sent.append(m)


def test_email_channel_sends(tmp_path):
    att = tmp_path / "cv.pdf"
    att.write_bytes(b"%PDF-1.4 test")
    ch = EmailChannel(smtp_factory=FakeSMTP, sender="Alex <alex@example.org>", user="alex", password="pw")
    ch.send("hr@firma.example", "Bewerbung", "Hallo", [att])
    m = FakeSMTP.sent[-1]
    assert m["To"] == "hr@firma.example" and m["Subject"] == "Bewerbung"
    assert [p.get_filename() for p in m.iter_attachments()] == ["cv.pdf"]


def test_call_list_csv():
    text = export_call_list([{"name": "Trattoria", "phone": "069 1", "website": "https://t.example", "call_script": "Hallo"}])
    rows = list(csv.DictReader(io.StringIO(text), delimiter=";"))
    assert rows[0]["name"] == "Trattoria" and rows[0]["call_script"] == "Hallo"
    assert safe_cell("=1+1") == "'=1+1" and safe_cell("+49 69 1") == "+49 69 1" and safe_cell(None) == ""
