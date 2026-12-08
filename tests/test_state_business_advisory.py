import datetime as dt
import unittest
import xml.etree.ElementTree as ET
from scripts import khs_state_business_advisory as a


NOW = dt.datetime(2026, 12, 2, tzinfo=dt.timezone.utc)
TITLE = "United States Warns of Heightened Risks for American Businesses Operating in China"
URL = "https://www.state.gov/releases/office-of-the-spokesman/2026/11/" + a.KNOWN_SLUG + "/"


def record(title=TITLE, url=URL, content=None):
    if content is None:
        content = ("<p>Departments of State and Homeland Security and Office of the United States Trade Representative "
                   "issued a joint China Business Advisory on risks for businesses, financial institutions, and individuals.</p>"
                   + "".join(f"<li>(Decree {n}) {' '.join(tokens)}</li>" for n, tokens, _ in a.DECREES))
    root = ET.Element("rss")
    item = ET.SubElement(ET.SubElement(root, "channel"), "item")
    for tag, value in (("link", url), ("title", title), ("pubDate", "Mon, 30 Nov 2026 20:00:00 +0000"),
            (a.CONTENT, f'<h1>{title}</h1><p class="article-meta__publish-date">November 30, 2026</p>'+content)):
        ET.SubElement(item, tag).text = value
    return ET.tostring(root)


class TestAdvisory(unittest.TestCase):
    def test_mixed_live_bundle_does_not_turn_a_statute_name_into_a_chip_restriction(self):
        from scripts import khs_policy_watch as watch
        self.assertIsNone(watch.classify_item({
            "source": "Federal Register presidential documents",
            "title": "Presidential Determination on Eligibility of the Syrian Arab Republic To Receive Defense Articles and Defense Services Under the Foreign Assistance Act of 1961 and the Arms Export Control Act",
            "summary": "Presidential Document; 2026-24499.",
            "document_type": "Presidential Document",
            "link": "https://www.federalregister.gov/d/2026-24499",
        }))

    def test_scoped_release(self):
        row, = a.parse_feed(record(), NOW)
        self.assertEqual(len(row["state_business_details"]), 6)
        self.assertEqual(row["policy_timeline"][0]["date"], "2026-11-30")
        self.assertIn("금지를 시행하거나 철수를 명령한 것이 아닙니다", row["policy_plain_summary"])
        self.assertEqual(a.parse_feed(record(), NOW + dt.timedelta(days=10)), [])
        self.assertEqual(a.parse_feed(record(url=URL.replace("www.state.gov", "example.org")), NOW), [])
        self.assertEqual(a.parse_feed(record().replace(b"asset seizures", b"other"), NOW), [])
        mismatched = ET.fromstring(record())
        mismatched.find("./channel/item/title").text = TITLE + " update"
        self.assertEqual(a.parse_feed(ET.tostring(mismatched), NOW), [])

    def test_subsequent_release_needs_issued_action_and_body_risk(self):
        title = "Updated Burma Business Advisory"
        link = URL.rsplit("/", 2)[0] + "/updated-burma-business-advisory/"
        content = "<p>The agencies issued a revised business advisory describing forced labor risks.</p>"
        row, = a.parse_feed(record(title, link, content), NOW)
        self.assertIn("미얀마", row["title_ko"])
        self.assertIn("강제노동", row["policy_plain_summary"])
        self.assertEqual(a.parse_feed(record(title, link, "<p>Our navigation lists business advisory risks.</p>"), NOW), [])
        self.assertEqual(a.parse_feed(record("China Travel Advisory", link, content), NOW), [])
