"""Private site layout. Render with no active account, data providers or model calls."""
from pathlib import Path
from html.parser import HTMLParser

from jinja2 import Environment, FileSystemLoader
import pytest


class ReadingStyles(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_reading = False
        self.css = ""

    def handle_starttag(self, tag, attrs):
        if tag == "style":
            self.in_reading = dict(attrs).get("id") == "astock-reading"

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_reading = False

    def handle_data(self, data):
        if self.in_reading:
            self.css += data


def styles(page, shared=False):
    env = Environment(loader=FileSystemLoader(Path("app/web/templates")), autoescape=True)
    output = env.get_template(page + ".html").render(page=page, share_mode=shared, chat_models=[])
    parser = ReadingStyles()
    parser.feed(output)
    return parser.css


@pytest.mark.parametrize("page", ["base", "decision", "trend", "macro", "mainline", "ambush_board",
                                  "tstock", "usmap", "diary", "journal", "market", "perception"])
def test_private_reading_width(page):
    css = styles(page)
    assert "max-width:1880px" in css and ".container.sector-read" in css
    assert "zoom:" not in css and "transform:" not in css
    assert "@media screen" in css


def test_special_layouts_and_sharing():
    assert not styles("base", shared=True)
    assert not styles("chat")
    assert "nav .brand {display:none}" not in styles("decision")
