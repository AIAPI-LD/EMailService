from mail_core import MailService


def main() -> None:
    service = MailService.from_config("mail_config.json")
    mailbox = service.acquire_mailbox("demo_signup")
    print(f"[mailbox] address={mailbox.address} expires_at={mailbox.expires_at}")

    mailbox, latest_raw = service.get_latest_raw("demo_signup")
    has_mail = bool(latest_raw and latest_raw.strip())
    print(f"[fetch] address={mailbox.address} has_mail={has_mail}")

    mailbox, code = service.get_verification_code("demo_signup", timeout_sec=30, poll_interval_sec=5)
    print(f"[code] address={mailbox.address} code={code}")


if __name__ == "__main__":
    main()
