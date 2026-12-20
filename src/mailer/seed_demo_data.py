from dataclasses import dataclass

from mailer.domain.records import ListType, NewRecipient
from mailer.domain.values import EmailAddress

FIRST_NAMES = (
    "Asha",
    "Ravi",
    "Meera",
    "Arjun",
    "Priya",
    "Kiran",
    "Divya",
    "Rohan",
    "Ananya",
    "Vikram",
    "Sneha",
    "Aditya",
    "Kavya",
    "Nikhil",
    "Ishita",
    "Rahul",
    "Pooja",
    "Varun",
    "Neha",
    "Karthik",
)
LAST_NAMES = (
    "Sharma",
    "Patel",
    "Reddy",
    "Nair",
    "Iyer",
    "Khan",
    "Das",
    "Menon",
    "Rao",
    "Singh",
    "Kulkarni",
    "Chopra",
    "Bose",
    "Pillai",
    "Desai",
    "Malhotra",
)
COLD_EVERY = 5
SEGMENTS = (
    "Retail partners (demo)",
    "Newsletter subscribers (demo)",
    "Workshop attendees (demo)",
    "Returning customers (demo)",
)


@dataclass(frozen=True)
class DemoTemplate:
    subject: str
    body: str


WELCOME_TEMPLATE = DemoTemplate(
    subject="Welcome to Demo Business, {{first_name}}",
    body=(
        "Hi {{first_name}},\n\n"
        "Welcome aboard. You are receiving this because you asked to hear "
        "from Demo Business, and we are glad you did.\n\n"
        "Each month we share one short update: new arrivals, useful tips "
        "for {{company}}, and early access to seasonal offers. No noise, "
        "and you can unsubscribe at any time with one click.\n\n"
        "Thanks for joining us,\n"
        "The Demo Business team"
    ),
)

NEWSLETTER_TEMPLATE = DemoTemplate(
    subject="Your Demo Business monthly update, {{first_name}}",
    body=(
        "Hi {{first_name}},\n\n"
        "Here is what is new at Demo Business this month: a refreshed "
        "catalogue, longer support hours, and a short guide our customers "
        "asked for.\n\n"
        "We picked these highlights with {{company}} in mind. Reply to "
        "this email if you would like the full guide as a PDF.\n\n"
        "Warm regards,\n"
        "The Demo Business team"
    ),
)

OFFER_TEMPLATE = DemoTemplate(
    subject="{{first_name}}, a seasonal offer from Demo Business",
    body=(
        "Hi {{first_name}},\n\n"
        "For the next two weeks, Demo Business customers get 15 percent "
        "off selected plans, with free onboarding for {{company}}.\n\n"
        "Reply to this email and we will hold the offer for you. No "
        "pressure if the timing is not right; the monthly update will "
        "keep you posted either way.\n\n"
        "Best wishes,\n"
        "The Demo Business team"
    ),
)


def demo_contacts(count: int, offset: int) -> tuple[NewRecipient, ...]:
    contacts: list[NewRecipient] = []
    for index in range(count):
        number = offset + index
        first = FIRST_NAMES[number % len(FIRST_NAMES)]
        last = LAST_NAMES[(number // len(FIRST_NAMES)) % len(LAST_NAMES)]
        contacts.append(
            NewRecipient(
                email=EmailAddress(
                    f"{first.lower()}.{last.lower()}{number}@demo-contacts.example.com"
                ),
                list_type=(
                    ListType.COLD
                    if number % COLD_EVERY == COLD_EVERY - 1
                    else ListType.OPT_IN
                ),
                first_name=first,
                last_name=last,
                company=SEGMENTS[number % len(SEGMENTS)],
            )
        )
    return tuple(contacts)
