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
            {"href": "/privacy", "label": "Privacy"},
            {"href": "/contact", "label": "Contact"},
        ),
        "footer": "VacuaInterval",
        "domain": "vacuainterval.com",  # TODO: replace before launch with the real domain
        "preview_image": "/static/preview.png",
        "preview_image_width": 1200,
        "preview_image_height": 630,
    },
    "forms": {
        "person_check": "What color is the sky on a clear day?",
    },
    "home": {
        "title": "VacuaInterval — one universe, a novel and a game",
        "description": "VacuaInterval is one universe. A graphic novel and a co-op game, Rift Wardens, grow from one shared canon.",
        "eyebrow": "VacuaInterval",
        "headline_line_one": "One universe.",
        "headline_line_two": "A novel and a game.",
        "lead": "A graphic novel, and a co-op game called Rift Wardens. Both grow from one shared canon, so the world keeps one shape in both.",
        "cards": (
            {
                "heading": "The graphic novel",
                "body": "Script, panels and lettering. In production now.",
            },
            {
                "heading": "Rift Wardens",
                "body": "A co-op game in the same world. Same rules, its own play.",
            },
            {
                "heading": "One canon",
                "body": "Characters, factions, timeline and style sit in one place. Neither product makes its own version.",
            },
        ),
        "canon": {
            "eyebrow": "From the canon",
            "image_slot": "Image slot",
            "source_line": "From the canon of VacuaInterval.",
        },
        "signup": {
            "heading": "Get the first pages",
            "body": "Join the list for the first issue preview and the first playtest. I send one mail to confirm your address.",
            "email_label": "Your email",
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
        "lead": "VacuaInterval is one universe. A graphic novel and a co-op game called Rift Wardens grow from one shared canon.",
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
        "title": "Rift Wardens — VacuaInterval",
        "description": "Rift Wardens is a co-op game in the VacuaInterval universe, in development. Join the list for the first playtest.",
        "eyebrow": "Rift Wardens",
        "heading": "Rift Wardens",
        "lead": "Rift Wardens is a co-op game in the VacuaInterval universe.",
        "body": "It is in development. Same rules, its own play.",
        "link": "Join the list for the first playtest",
    },
    "services": {
        "title": "Services — VacuaInterval",
        "description": "Repair and a monthly watch for GitHub Actions on one repository. $19.77 a month for each repository, cancel any time.",
        "eyebrow": "Services",
        "heading": "I repair and watch GitHub Actions.",
        "lead": "For small teams, I fix broken automation on one repository and keep watch on it each month.",
        "price": "$19.77 a month for each repository",
        "price_note": "Cancel any time.",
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
            "button": "Send request",
        },
        "start_heading": "How it starts",
        "start": "Send the request form above. I reply by email with the next step and a payment link.",
        "stop_heading": "How it stops",
        "stop": "Cancel any time. Send a note and I stop the watch for that repository.",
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
        "title": "Sample report — VacuaInterval",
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
                    "One check failed after a stored key expired.",
                    "The release step ran twice for the same change.",
                    "The clean-up job failed when there was nothing to remove.",
                ),
            },
            {
                "heading": "What was fixed",
                "lines": (
                    "The stored key was renewed, and the check passed again.",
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
        "back_link": "Back to services",
        "request_link": "Request a scan",
    },
    "privacy": {
        "title": "Privacy — VacuaInterval",
        "description": "How the VacuaInterval site uses your email address and how to remove it.",
        "eyebrow": "Privacy",
        "heading": "Privacy",
        "lead": "The site uses your email address for one thing: the VacuaInterval list.",
        "what_happens": "When you sign up, the site keeps your email address and sends one link to confirm it. Until you open that link, you are not on the list. Once you confirm, the address is used only for this one list, for the first pages and the first playtest. No other mail.",
        "how_to_remove": "You can remove your email at any time with the Remove my email link on the signup page.",
    },
    "contact": {
        "title": "Contact — VacuaInterval",
        "description": "How to contact VacuaInterval.",
        "eyebrow": "Contact",
        "heading": "Contact",
        "address_label": "Contact address:",
        "address": "contact@example.com",  # TODO: replace before launch with a real contact address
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
        "health_ok": "ok",
        "health_down": "database unavailable",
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
