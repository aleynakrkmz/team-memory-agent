"""Turn AMI manual annotations (words + dialogue acts) into transcript lines "Speaker: text".

Usage: python ami_convert.py <ami_dir> <meeting_id> > out.txt
One line per run of consecutive dialogue acts by the same speaker, in start-time order.
Speakers are named by their AMI role (meetings.xml): PM, Marketing, Interface, Industrial.
"""
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

NITE = "{http://nite.sourceforge.net/}"
ROLE_NAME = {"PM": "Project-Manager", "ME": "Marketing", "UI": "Interface", "ID": "Industrial"}


def roles(ami: Path, meeting: str) -> dict[str, str]:
    tree = ET.parse(ami / "corpusResources" / "meetings.xml")
    for m in tree.iter("meeting"):
        if m.get("observation") == meeting:
            return {s.get("nxt_agent"): ROLE_NAME[s.get("role")] for s in m.iter("speaker")}
    raise SystemExit(f"no meeting {meeting}")


def words(ami: Path, meeting: str, spk: str):
    out = []
    for el in ET.parse(ami / "words" / f"{meeting}.{spk}.words.xml").getroot():
        wid = el.get(NITE + "id")
        out.append((wid, el.tag, el.get("starttime"), (el.text or "").strip(), el.get("punc") == "true"))
    return out


def acts(ami: Path, meeting: str, spk: str):
    ws = words(ami, meeting, spk)
    index = {w[0]: i for i, w in enumerate(ws)}
    f = ami / "dialogueActs" / f"{meeting}.{spk}.dialog-act.xml"
    for d in ET.parse(f).getroot():
        child = d.find(NITE + "child")
        ids = re.findall(r"id\(([^)]+)\)", child.get("href"))
        a, b = index[ids[0]], index[ids[-1]]
        text, start = "", None
        for _, tag, st, tok, punc in ws[a:b + 1]:
            if tag != "w" or not tok:
                continue
            if start is None and st:
                start = float(st)
            text += tok if punc or not text else " " + tok
        if text and start is not None:
            yield start, spk, text


def main():
    ami, meeting = Path(sys.argv[1]), sys.argv[2]
    names = roles(ami, meeting)
    items = sorted(x for spk in names for x in acts(ami, meeting, spk))
    lines = []
    for _, spk, text in items:
        if lines and lines[-1][0] == names[spk]:
            lines[-1][1] += " " + text
        else:
            lines.append([names[spk], text])
    for name, text in lines:
        print(f"{name}: {text}")


if __name__ == "__main__":
    main()
