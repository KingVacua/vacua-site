"""Every public word shown on the VacuaInterval site.

Edit a string here to change the site. Keep each line plain and short.
A line with a `TODO` comment must be replaced before launch.
"""

CONTENT = {
    "site": {
        "name": "VacuaInterval",
        "default_title": "VacuaInterval",
        "default_description": "VacuaInterval — one universe, a novel and a game.",
        "skip_link": "Skip to content",
        "nav_label": "Main",
        "nav": (
            {"href": "/universe", "label": "Universe"},
            {"href": "/novel", "label": "Novel"},
            {"href": "/game", "label": "Game"},
            {"href": "/services", "label": "Services"},
            {"href": "/checks", "label": "Checks"},
            {"href": "/privacy", "label": "Privacy"},
            {"href": "/contact", "label": "Contact"},
        ),
        "service_name": "GitHub Actions audit and repair",
        "footer": "VacuaInterval",
        "footer_promise": "I repair and watch your automation.",
        "contact_href": "/contact",
        "contact_label": "Contact",
        "domain": "vacuainterval.com",
        "preview_image": "/static/preview.png",
        "preview_image_width": 1200,
        "preview_image_height": 630,
    },
    "forms": {
        "person_check": "What color is the sky on a clear day?",
    },
    "payments": {
        "paypal": "https://paypal.me/Jermontpowell",
        "cashapp": "https://cash.app/$Jermontpowell6",
    },
    "pricing": {
        "price": "$9.77 a month for each repository",
        "one_time": "$7.77 one time",
        "pack": "$5 one time",
        "note": "Cancel any time.",
        "cta": "Request a scan",
        "cta_href": "/services#request",
    },
    "first_visit": {
        "heading": "Start here.",
        "anchor": "start-here",
        "steps": (
            {
                "label": "What this is",
                "text": "I check, repair and watch GitHub Actions for your repository.",
            },
            {
                "label": "Who it is for",
                "text": "Small teams and solo builders who use GitHub Actions to test, build and release.",
            },
            {
                "label": "What you get",
                "text": "A complete check, fixes you review and a short report each month.",
            },
            {
                "label": "Price and how to start",
                "text": "The price is one flat monthly fee for each repository, and you start by sending your repository address.",
            },
        ),
        "strip": {
            "label": "Start here",
            "lead": "New to VacuaInterval?",
            "href": "/#start-here",
        },
    },
    "home": {
        "title": "VacuaInterval — GitHub Actions audit and repair",
        "description": "I check, repair and watch GitHub Actions on one repository. {cancel}",
        "eyebrow": "GitHub Actions, handled",
        "headline_line_one": "GitHub Actions that keep working.",
        "headline_line_two": "Fixed for you, watched every month.",
        "lead": "When a check fails or a release step stops, your work waits. I find what is broken in your GitHub Actions, fix it, and keep watch each month.",
        "cta_note": "Send your repository address. I reply by email with the next step.",
        "what_heading": "What you get",
        "cards": (
            {
                "heading": "A full check",
                "body": "A scan of your GitHub Actions finds broken checks and weak spots.",
            },
            {
                "heading": "Fixes you review",
                "body": "I send small fixes as changes you read and accept. Checks stay in place so the same break stays fixed.",
            },
            {
                "heading": "A monthly watch",
                "body": "Each month I look for new breaks and send a short report with what I found and what I did.",
            },
        ),
        "who_heading": "Who it is for",
        "who": "Small teams and solo builders who rely on GitHub Actions to test, build and release, and who want it to work without the worry.",
        "next_heading": "Start with one repository.",
        "next_body": "Tell me your name, your email and the repository address. I reply by email with the next step and a payment link.",
        "faq_link": "Read the FAQ",
        "fix_link": "Fix a failing job",
        "canon": {
            "eyebrow": "From the canon",
            "image_slot": "Image slot",
            "source_line": "From the canon of VacuaInterval.",
        },
        "signup": {
            "heading": "Get the first pages",
            "body": "Join the list for the first issue preview and the first playtest. I send one mail to confirm your address.",
            "email_label": "Your email",
            "email_hint": "I send one mail to confirm your address. No other mail.",
            "person_check_hint": "Type your answer.",
            "button": "Join the list",
        },
        "states": {
            "confirmed": {
                "heading": "Your address is confirmed.",
                "body": "You are on the list. I will write when the first pages and the first playtest open. No other mail.",
            },
            "already": {
                "heading": "You are on the list.",
                "body": "That address was already confirmed. Nothing changed.",
            },
            "check": {
                "heading": "Check your email.",
                "body": "I sent one mail with one link. Open the link to confirm your address. Until you do, you are not on the list.",
            },
            "waiting": {
                "heading": "Check your email.",
                "body": "This address is already waiting for confirmation. Open the link in the mail I sent earlier. If that link has expired, sign up again.",
            },
            "unsent": {
                "heading": "Saved, not confirmed.",
                "body": "I could not send the email. Try again later.",
            },
            "unreachable": {
                "heading": "Saved, not confirmed.",
                "body": "I could not send the email. Try again later.",
            },
        },
        "errors": {
            "bad": "That email looks wrong. Check it and try again.",
            "offline": "The list opens soon. Try again later.",
            "link": "That link is not valid. Sign up again to get a new one.",
            "expired": "That link has expired. Sign up again to get a new one.",
        },
        "status": "In production. No date yet. The list hears first.",
        "count_line": "{count} confirmed on the list.",
    },
    "universe": {
        "title": "The universe — VacuaInterval",
        "description": "What VacuaInterval is: one universe, with a graphic novel and a co-op game sharing one canon.",
        "eyebrow": "The universe",
        "heading": "One universe, one canon.",
        "lead": "VacuaInterval is one universe. A graphic novel and a co-op game called Unacceptable Online grow from one shared canon.",
        "body": "Characters, factions, timeline and style sit in one place. Neither product makes its own version.",
    },
    "novel": {
        "title": "The graphic novel — VacuaInterval",
        "description": "The VacuaInterval graphic novel is in production. Join the list for the first pages.",
        "eyebrow": "The graphic novel",
        "heading": "The graphic novel",
        "lead": "The VacuaInterval graphic novel is in production.",
        "body": "Script, panels and lettering.",
        "link": "Join the list for the first pages",
    },
    "game": {
        "title": "Unacceptable Online — VacuaInterval",
        "description": "Unacceptable Online is a co-op game in the VacuaInterval universe, in development. Join the list for the first playtest.",
        "eyebrow": "Unacceptable Online",
        "heading": "Unacceptable Online",
        "lead": "Unacceptable Online is a co-op game in the VacuaInterval universe.",
        "body": "It is in development. Same rules, its own play.",
        "link": "Join the list for the first playtest",
    },
    "pack": {
        "title": "Field guide pack — VacuaInterval",
        "description": "A small pack of guides and ready-to-copy workflow files. {cancel}",
        "eyebrow": "Field guide pack",
        "heading": "Field guide pack",
        "lead": "A small pack of our guides and ready-to-copy workflow files.",
    },
    "report": {
        "title": "One-time report — VacuaInterval",
        "description": "One repository, one scan, one written report. {cancel}",
        "eyebrow": "One-time report",
        "heading": "One repository, one scan, one written report.",
        "lead": "I scan one repository once and write a report that names each problem and the smallest fix for it.",
        "form": None,
    },
    "services": {
        "title": "Services — VacuaInterval",
        "description": "Repair and a monthly watch for GitHub Actions on one repository. {cancel}",
        "eyebrow": "Services",
        "heading": "I repair and watch GitHub Actions.",
        "lead": "For small teams, I fix broken automation on one repository and keep watch on it each month.",
        "what_heading": "What you get",
        "what": (
            "A scan of your repository to find broken checks and weak spots.",
            "Fixes for real problems in your checks, sent as changes you review and accept.",
            "Checks that keep those problems fixed.",
            "A monthly watch for new breaks.",
        ),
        "form": {
            "heading": "Request a scan",
            "body": "Tell me your name, your email and the repository address.",
            "name_label": "Your name",
            "email_label": "Your email",
            "repository_label": "Repository address",
            "note_label": "One optional line",
            "button": "Request a scan",
        },
        "start_heading": "How it starts",
        "start": "Send the request form above. I reply by email with the next step and a payment link.",
        "stop_heading": "How it stops",
        "stop": "{cancel} Send a note and I stop the watch for that repository.",
        "sample_link": "See a sample report",
        "sent": "Thank you. Your request is saved. I reply by email with the next step.",
        "errors": {
            "name": "Add your name and try again.",
            "email": "That email looks wrong. Check it and try again.",
            "repository": "Add the repository address and try again.",
            "too_long": "One field is too long. Shorten it and send it again.",
            "bad_form": "That request form is not valid. Send it again with your name, email and repository address.",
            "too_many": "Too many request tries. Wait a few minutes and try again.",
            "too_big": "That request is too big. Send it again with a shorter line.",
            "unavailable": "The request form is closed right now. Try again later.",
        },
    },
    "services_sample": {
        "title": "Sample monthly report — VacuaInterval",
        "description": "A short sample report for a made-up repository: what was checked, what was found, what was fixed and what stays watched.",
        "eyebrow": "Sample report",
        "heading": "Sample report",
        "lead": "A made-up repository, shown to give the shape of a monthly report.",
        "repository_label": "Repository:",
        "repository": "maple-books",
        "sections": (
            {
                "heading": "What was checked",
                "lines": (
                    "The checks that run when code changes.",
                    "The release step that publishes the app.",
                    "The scheduled job that removes old build output.",
                ),
            },
            {
                "heading": "What was found",
                "lines": (
                    "One check failed because a job asked for write access at the top level.",
                    "The release step ran twice for the same change.",
                    "The clean-up job failed when there was nothing to remove.",
                ),
            },
            {
                "heading": "What was fixed",
                "lines": (
                    "The job now asks for read access only, and the check passed again.",
                    "The release step now waits for the check once.",
                    "The clean-up job now ends cleanly when there is nothing to remove.",
                ),
            },
            {
                "heading": "What stays watched",
                "lines": (
                    "The checks on each change.",
                    "The release step.",
                    "The scheduled clean-up job.",
                ),
            },
        ),
        "work_link": "See what a customer gets",
        "back_link": "Back to services",
        "request_link": "Request a scan",
    },
    "sample_work": {
        "title": "Sample report: what you get — VacuaInterval",
        "description": "A sample repository, not a customer: what was checked, what was found, what was fixed and what it cost.",
        "eyebrow": "Sample report",
        "heading": "What a customer gets.",
        "lead": "This is a sample repository, not a customer. It shows what a customer gets from the same report code.",
        "checked_heading": "What was checked",
        "found_heading": "What was found",
        "fixed_heading": "What was fixed",
        "fixed": (
            "Fixes go out as changes you review and accept.",
            "High and Medium findings come first. Low advice is yours to keep or skip.",
            "Each fixed problem gets a check, so it stays fixed.",
        ),
        "cost_heading": "What it cost",
        "back_link": "Back to services",
    },
    "sample_report": {
        "title": "Sample report — VacuaInterval",
        "description": "A current sample report for a sample repository, not a customer: pass and fail lines, counts by severity, the three worst findings, what to fix first, and what you get each month.",
        "eyebrow": "Sample report",
        "heading": "A real sample report.",
        "example_line": "This is a sample repository, not a customer. Every check, count and line comes from the report code.",
        "sample_note": "Sample repository only. This is not a customer report.",
        "last_updated_label": "Last updated",
        "checked_heading": "What was checked",
        "counts_heading": "Counts by severity",
        "findings_heading": "The three worst findings",
        "fix_heading": "What to fix first and why",
        "clean_heading": "When no problems are found",
        "monthly_heading": "What you get each month",
        "cost_heading": "What it cost",
        "work_link": "See what a customer gets",
        "faq_link": "Read the FAQ",
        "limits_link": "See the limits",
        "file_label": "File",
        "line_label": "Line",
        "back_link": "Back to services",
        "request_link": "Request a scan",
    },
    "checks": {
        "title": "What I check — VacuaInterval",
        "description": "The checks that run on your GitHub Actions: permissions, timeouts, concurrency, secrets and more.",
        "eyebrow": "What I check",
        "heading": "What is broken in your automation.",
        "lead": "A failing check or a stalled release step has a cause. These checks find it in your GitHub Actions files.",
        "nav_label": "Checks",
    },
    "faq": {
        "title": "FAQ — VacuaInterval",
        "description": "Answers about what the GitHub Actions scan checks, fixes, the monthly watch, billing, cancellation, secrets and limits.",
        "eyebrow": "FAQ",
        "heading": "Questions buyers ask.",
        "nav_label": "FAQ",
        "updated_label": "Last updated",
        "questions": (
            {
                "q": "What does a scan check?",
                "a": "A scan reads the automation files in one repository and runs six checks:",
            },
            {
                "q": "How long does a fix take?",
                "a": "There is no set time for a fix. I reply by email with the next step and a payment link. Fixes are sent as small changes you review and accept.",
            },
            {
                "q": "What happens when a check keeps failing?",
                "a": "When a check keeps failing, it stays on the list. Each month you get a new report with the same checks and a list of new findings. Fixes are sent as small changes you review and accept. I do not promise green checks during a third-party outage.",
            },
            {
                "q": "What do I need to give you?",
                "a": "The request form asks for your name, your email and the repository address, plus one optional line. Do not send secrets or access details. The form takes up to 100 characters for your name, 254 for your email, 300 for the repository address and 500 for the optional line.",
            },
            {
                "q": "How do I reach you?",
                "a": "Send the request form on the Services page. I reply by email to the address you give me. For anything else, use the Contact page.",
            },
            {
                "q": "How does billing and cancel work?",
                "a": "The price is one flat monthly fee for each repository. The site takes no payment. I reply by email with the next step and a payment link. {cancel} Send a note and I stop the watch for that repository.",
            },
            {
                "q": "What will you not touch in my repository?",
                "a": "Only automation files that the scan finds and you accept are changed. I do not build new automation or add features to your repository. You decide what your product does. I work only in the repository you name.",
            },
            {
                "q": "What happens to secrets?",
                "a": "I do not ask for secrets, store them or handle secret values. Do not send secrets or access details. I have no access to your data beyond what you send. If a finding involves a secret, I tell you the file and line to check without seeing the value.",
            },
            {
                "q": "What do the 30 days of watching cover?",
                "a": "A month of watching is 30 days for one repository. Each month you get a new report with the same checks and a list of new findings. New breaks found in that period are fixed the same way. Fixes are sent as small changes you review and accept.",
            },
        ),
        "cost_heading": "What it cost",
        "limits_link": "Read the limits",
        "fix_link": "Find a fix for a failing job",
        "work_link": "See the sample report",
    },
    "limits": {
        "title": "Limits — VacuaInterval",
        "description": "Plain limits for the VacuaInterval service: no new features, no product choices, no secrets handling, no access to your data beyond what you send me, no green guarantee during third-party outages and no work outside your repository.",
        "eyebrow": "Limits",
        "heading": "What this service does not do.",
        "lead": "Plain limits, so you know what you are buying.",
        "nav_label": "Limits",
        "updated_label": "Last updated",
        "closing": "These limits are part of the service.",
        "faq_link": "Read the FAQ",
        "services_link": "Back to services",
    },
    "privacy": {
        "title": "Privacy — VacuaInterval",
        "description": "What the VacuaInterval site keeps, what it does not collect, and how to remove your email.",
        "eyebrow": "Privacy",
        "heading": "Privacy",
        "lead": "The site has no accounts to create and no sign-in. It takes no payments and does not collect card or bank details on the site.",
        "what_happens": "The site keeps what you send through the waitlist or service request form, plus the network address used for rate limits and form refusal counts. When you join the waitlist, the site keeps your email address and sends one confirmation mail with a link. Open the link to confirm your address. Until you do, you are not on the list. Once you confirm, the address is used only for this one list, for the first pages and the first playtest. No other mail.",
        "how_to_remove": "To ask for removal, use the Remove my email link on the signup page. The link removes your email from the list. You can do this at any time.",
    },
    "contact": {
        "title": "Contact — VacuaInterval",
        "description": "How to contact VacuaInterval.",
        "eyebrow": "Contact",
        "heading": "Contact",
        "address_label": "Contact address:",
        "address": "powellmonty13@gmail.com",
    },
    "not_found": {
        "title": "Page not found — VacuaInterval",
        "description": "The page you asked for does not exist on VacuaInterval.",
        "eyebrow": "404",
        "heading": "Page not found.",
        "body": "That page does not exist.",
        "link": "Go to the home page",
    },
    "signup_link": {
        "title": "VacuaInterval — check your email",
        "description": "Check your email to confirm your address for the VacuaInterval list.",
        "eyebrow": "VacuaInterval",
        "heading": "Check your email.",
        "body": "I sent one mail with one link. Open the link to confirm your address. Until you do, you are not on the list.",
        "keep_line": "Keep this link. You can use it to remove your email from the list.",
        "link": "Remove my email",
        "status": "In production. No date yet. The list hears first.",
    },
    "leave_result": {
        "title": "VacuaInterval — leave the list",
        "description": "Leave the VacuaInterval waitlist.",
        "eyebrow": "VacuaInterval",
        "removed": {
            "heading": "You are off the list.",
            "body": "Your address was removed. You will not get mail from this list.",
        },
        "invalid": {
            "heading": "That link is not valid.",
            "body": "Nothing changed. Use the removal link from your signup page.",
        },
        "back_link": "Back to the home page",
    },
    "responses": {
        "too_many": "Too many tries. Wait a few minutes and try again.",
        "too_big": "That signup is too big. Send it again with just your email.",
        "too_long": "One field is too long. Shorten it and send it again.",
        "bad_form": "That signup form is not valid. Send it again with your email.",
        "owner_wait": "Too many tries. Wait a few minutes and try again.",
        "health_ok": "ok",
        "health_down": "not available",
    },
    "security": {
        "contact": "Contact: mailto:{address}",
    },
    "robots": {
        "user_agent": "User-agent: *",
        "allow": "Allow: {path}",
        "sitemap": "Sitemap: {base}/sitemap.xml",
    },
    "email": {
        "subject": "Confirm your address for the VacuaInterval list",
        "text": "Hello,\n\nOpen this link to confirm your address for the VacuaInterval list:\n\n{link}\n\nThe link works for 48 hours and confirms one address.\nIf you did not ask for it, ignore this mail. Nothing happens.\n",
        "request_owner": {
            "subject": "New service request from {name}",
            "text": "New service request.\n\nName: {name}\nEmail: {email}\nRepository: {repository}\nNote: {note}\n",
            "html": "<!doctype html>\n<html lang='en'>\n<body>\n<p>New service request.</p>\n<p>Name: {name}<br>Email: {email}<br>Repository: {repository}<br>Note: {note}</p>\n</body>\n</html>\n",
        },
        "request_visitor": {
            "subject": "Your VacuaInterval service request arrived",
            "text": "Hello {name},\n\nYour service request for {repository} arrived.\n\nI reply by email with the next step and a payment link.\n\nTo stop, reply to this email and say that you want to stop.\n",
            "html": "<!doctype html>\n<html lang='en'>\n<body>\n<p>Hello {name},</p>\n<p>Your service request for {repository} arrived.</p>\n<p>I reply by email with the next step and a payment link.</p>\n<p>To stop, reply to this email and say that you want to stop.</p>\n</body>\n</html>\n",
        },
        "test": {
            "subject": "VacuaInterval test mail",
            "text": "Hello,\n\nThis is a test mail from the VacuaInterval site. Mail works.\n",
        },
    },
}

CONTENT["pricing"]["monthly"] = CONTENT["pricing"]["price"]
CONTENT["pricing"]["monthly_price"] = CONTENT["pricing"]["price"]
CONTENT["pricing"]["one_time_price"] = CONTENT["pricing"]["one_time"]
CONTENT["pricing"]["pack_price"] = CONTENT["pricing"]["pack"]
CONTENT["report"]["form"] = CONTENT["services"]["form"]
CONTENT["report"]["errors"] = CONTENT["services"]["errors"]
CONTENT["report"]["sent"] = "We send a numbered invoice, and the $7.77 is paid once with PayPal or Cash App."
CONTENT["report"]["back_link"] = "Back to services"
CONTENT["pack"]["form"] = CONTENT["services"]["form"]
CONTENT["pack"]["errors"] = CONTENT["services"]["errors"]
CONTENT["pack"]["sent"] = "The invoice arrives by mail, and the pack follows once the $5 is paid."
