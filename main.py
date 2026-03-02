import os.path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

# --- Signal rules (school/work/job) ---
KEEP_DOMAIN_EXACT = {
    "student.uml.edu",  # keep exact entries if you want
}

KEEP_DOMAIN_SUFFIXES = {
    "uml.edu",          # keeps anything ending in uml.edu (e.g., goto.uml.edu)
}

KEEP_KEYWORDS = {
    "interview", "assessment", "application", "offer", "recruiter",
    "career", "career fair", "deadline", "intern", "internship", "co-op", "coop",
    "job alert", "job alerts", "new jobs", "hiring", "talent acquisition",
    "assignment", "quiz", "exam", "midterm", "final", "registration", "course",
    "canvas", "blackboard", "grade",
    "next steps", "phone screen", "onsite", "technical", "coding challenge",
}

# Optional: known job/work domains you trust (add over time)
KEEP_DOMAINS_EXTRA = {
    "axcelis.com",
    "ziprecruiter.com",
    "ihire.com",
    "glassdoor.com",
    "indeed.com",
    "linkedin.com",   # careful: LinkedIn newsletters exist; keywords decide
    "handshake.com",
    "myworkday.com",
    "workday.com",
}

# --- Labels you create in Gmail UI ---
NOISE_LABEL_NAME = "Noise"
KEEP_LABEL_NAME = "Keep-School-Job"  # optional but recommended

# --- Safety rails: don't label these as Noise ---
PROTECT_LABELS = {
    "STARRED",
    "IMPORTANT",
}
if not os.path.exists("credentials.json"):
    raise RuntimeError(
        "credentials.json not found.\n"
        "Download OAuth credentials from Google Cloud Console\n"
        "and place the file in this directory."
    )
flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
def get_gmail_service():
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
            creds = flow.run_local_server(port=0)
        with open("token.json", "w") as token:
            token.write(creds.to_json())

    return build("gmail", "v1", credentials=creds)

def get_label_id(service, label_name: str) -> str:
    labels = service.users().labels().list(userId="me").execute().get("labels", [])
    for lab in labels:
        if lab.get("name") == label_name:
            return lab["id"]
    raise RuntimeError(f'Label "{label_name}" not found. Create it in Gmail first.')

def extract_domain(from_header: str) -> str:
    # simple extraction; good enough for this use
    s = (from_header or "").lower()
    if "<" in s and ">" in s:
        s = s.split("<", 1)[1].split(">", 1)[0]
    if "@" in s:
        return s.split("@", 1)[1].strip()
    return ""

def is_keep(from_header: str, subject: str) -> bool:
    subj = (subject or "").lower()
    domain = extract_domain(from_header)

    # keep any school suffix, e.g., goto.uml.edu, cs.uml.edu, etc.
    if any(domain.endswith(suf) for suf in KEEP_DOMAIN_SUFFIXES):
        return True

    if domain in KEEP_DOMAIN_EXACT:
        return True

    if domain in KEEP_DOMAINS_EXTRA:
        # still require a weak signal to avoid keeping pure newsletters from big domains
        # (LinkedIn is the main reason this exists)
        if any(k in subj for k in KEEP_KEYWORDS):
            return True
        # if you want all of these domains kept regardless, just return True here
        # return True

    # keyword-based keep
    if any(k in subj for k in KEEP_KEYWORDS):
        return True

    return False

def add_label(service, msg_id: str, add_ids=None, remove_ids=None):
    service.users().messages().modify(
        userId="me",
        id=msg_id,
        body={
            "addLabelIds": add_ids or [],
            "removeLabelIds": remove_ids or [],
        },
    ).execute()

def main():
    service = get_gmail_service()

    noise_label_id = get_label_id(service, NOISE_LABEL_NAME)

    # Keep label is optional, but recommended so you can review what was considered signal
    keep_label_id = None
    try:
        keep_label_id = get_label_id(service, KEEP_LABEL_NAME)
    except RuntimeError:
        # If you haven't created it yet, we just won't apply it.
        keep_label_id = None

    results = service.users().messages().list(
        userId="me",
        q="newer_than:7d in:inbox -in:spam -in:trash",
        maxResults=50,
    ).execute()
    messages = results.get("messages", [])

    if not messages:
        print("No messages found.")
        return

    dry_run = True  # <- switch to False when you're confident

    for m in messages:
        msg = service.users().messages().get(
            userId="me",
            id=m["id"],
            format="metadata",
            metadataHeaders=["From", "Subject", "Date"],
        ).execute()

        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        from_h = headers.get("From", "")
        subject = headers.get("Subject", "")
        date = headers.get("Date", "")

        label_ids = set(msg.get("labelIds", []))

        # Safety: never label starred/important as Noise
        if label_ids & PROTECT_LABELS:
            print("[PROTECTED]", date, "|", from_h, "|", subject)
            continue

        if is_keep(from_h, subject):
            print("[KEEP ]", date, "|", from_h, "|", subject)
            if (not dry_run) and keep_label_id:
                add_label(service, m["id"], add_ids=[keep_label_id])
        else:
            # New goal: everything that isn't signal becomes Noise
            print("[NOISE]", date, "|", from_h, "|", subject)
            if not dry_run:
                add_label(service, m["id"], add_ids=[noise_label_id])

    if dry_run:
        print("\nDry run only: no labels applied. Set dry_run=False to apply.")

if __name__ == "__main__":
    main()