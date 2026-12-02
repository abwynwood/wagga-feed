#!/usr/bin/env python3
"""Generate a compact RSS feed showing the nearest past/upcoming solstices for Wynwood."""
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import html

import ephem

TIMEZONE = ZoneInfo("Australia/Sydney")
OUTPUT_FILE = Path(__file__).with_name("solstice.xml")
LOCATION_NAME = "Wynwood NSW"


def event_local_date(event):
    return event.datetime().replace(tzinfo=timezone.utc).astimezone(TIMEZONE).date()


def solstice_status(previous_event, next_event, today):
    previous_date = event_local_date(previous_event)
    next_date = event_local_date(next_event)

    if previous_date == today or next_date == today:
        event_date = today
        return event_date, "Today"

    # Show whichever occurrence is closer: the one just passed or the next one.
    # This means each solstice line naturally switches from "In X days" to
    # "X days ago" after that solstice has occurred.
    if (today - previous_date).days <= (next_date - today).days:
        days = (today - previous_date).days
        return previous_date, f"{days} days ago"

    days = (next_date - today).days
    return next_date, f"In {days} days"


def format_line(emoji, name, event_date, status):
    date_text = event_date.strftime("%-d %b")
    return f"{emoji} {name} solstice · {date_text} · {status}"


def main():
    now = ephem.now()
    today = datetime.now(TIMEZONE).date()

    # PyEphem names solstices for the Northern Hemisphere; Wynwood is in
    # the Southern Hemisphere, so December's winter_solstice is our summer.
    summer_previous = ephem.previous_winter_solstice(now)
    summer_next = ephem.next_winter_solstice(now)
    winter_previous = ephem.previous_summer_solstice(now)
    winter_next = ephem.next_summer_solstice(now)

    summer_date, summer_status = solstice_status(
        summer_previous, summer_next, today
    )
    winter_date, winter_status = solstice_status(
        winter_previous, winter_next, today
    )

    lines = [
        format_line("☀️", "Summer", summer_date, summer_status),
        format_line("❄️", "Winter", winter_date, winter_status),
    ]
    description = (
        '<div style="width:100%;text-align:left;font-size:18px;line-height:1.5;">'
        + "<br>".join(html.escape(line) for line in lines)
        + "</div>"
    )

    published = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title> </title>
    <link>https://github.com/abwynwood/wagga-feed</link>
    <description><![CDATA[{description}]]></description>
    <language>en-au</language>
    <item>
      <title> </title>
      <link>https://github.com/abwynwood/wagga-feed</link>
      <guid>solstices-wynwood-nsw</guid>
      <pubDate>{published}</pubDate>
      <description><![CDATA[{description}]]></description>
    </item>
  </channel>
</rss>
'''
    OUTPUT_FILE.write_text(xml, encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
