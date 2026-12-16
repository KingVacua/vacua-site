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
            {"href": "/privacy", "label": "Privacy"},
            {"href": "/contact", "label": "Contact"},
        ),
        "footer": "VacuaInterval",
        "domain": "vacuainterval.com",  # TODO: replace before launch with the real domain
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
        "back_link": "Back to the page",
    },
    "responses": {
        "too_many": "Too many tries. Wait a few minutes and try again.",
        "too_big": "That signup is too big. Send it again with just your email.",
        "bad_form": "That signup form is not valid. Send it again with your email.",
        "health_ok": "ok",
        "health_down": "database unavailable",
    },
    "robots": {
        "user_agent": "User-agent: *",
        "allow": "Allow: {path}",
        "sitemap": "Sitemap: {base}/sitemap.xml",
    },
    "email": {
        "subject": "Confirm your address for the VacuaInterval list",
        "text": "Hello,\n\nOpen this link to confirm your address for the VacuaInterval list:\n\n{link}\n\nThe link works for 48 hours and confirms one address.\nIf you did not ask for it, ignore this mail. Nothing happens.\n",
    },
}
