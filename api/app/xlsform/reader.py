"""Read the cell values of an XLSForm's sheets from an `.xlsx` file, and nothing else.

The file comes from whoever uploads it, so it is read as hostile:

* An `.xlsx` is a zip of XML parts. Only the parts needed are opened (the workbook, its relationships, the shared
  strings and the `survey`, `choices` and `settings` sheets), each read by counting the bytes as they come out of the
  zip, never by trusting the size the zip declares. A part that would unpack past its cap, or the parts together past
  theirs, is refused as soon as the count passes it: a small file that unpacks into gigabytes stops at the cap.
* The bytes are not the whole cost: XML read into objects takes many times its size, and a few kilobytes can unpack
  into millions of empty elements. So a part is read in pieces and counted as it is read (see "How much XML is read
  and held" below). The two small parts are kept whole under a small cap; the shared strings and the sheets are never
  held whole: each string and each cell is built, read as it closes and let go, and nothing else in them is built.
* What a part costs beyond its elements is capped too. The parser keeps every different element and attribute name
  it meets for as long as it reads the part, and writes a namespace's whole name in front of every name under it; so
  the different names, the namespace prefixes and the length of a name are each capped. One long text that many
  cells point at is held once, however many cells use it, and the text of a sheet's cells has a cap in all.
* A number read from the file is used only inside the range a spreadsheet gives it (a row number from 1 to
  1,048,576); outside it, the reader counts for itself.
* A part holding a DOCTYPE or an ENTITY is refused before it is parsed (a spreadsheet's XML has neither), which closes
  entity expansion; the standard parser fetches nothing.
* A sheet is found through the workbook's own relationships; its target is only ever a name looked up inside the zip.
  Nothing is written to disk.
* Only a cell's stored value is read (`<v>`, or inline text). A formula (`<f>`) is never read, let alone worked out:
  where the spreadsheet saved a value with it, that value is used; where it did not, the cell is empty.

Every refusal is `XlsxError` with one plain sentence for the person who sent the file: whatever the zip or the XML
reader raises on a damaged file is caught here and said that way.
"""
from __future__ import annotations

import codecs
import io
import posixpath
import re
import struct
import sys
import zipfile
import zlib
import xml.etree.ElementTree as ET

MAX_FILE_BYTES = 5 * 1024 * 1024        # the file as uploaded
MAX_ENTRIES = 1000                      # entries in the zip's listing
MAX_PART_BYTES = 10 * 1024 * 1024       # one part, unpacked
MAX_TOTAL_BYTES = 25 * 1024 * 1024      # every part read, unpacked
MAX_ROWS = {"survey": 2000, "choices": 20000, "settings": 50}
MAX_COLUMNS = 200
MAX_CELL_CHARS = 10_000
SHEETS = ("survey", "choices", "settings")

# How much XML is read and held. A node is an element or one of its attributes: each costs memory of its own once
# read (an empty element some 80 bytes, an attribute up to a few hundred), so both are counted, as they are read.
#
# The workbook and its relationships are kept whole while the sheets are found. A real one lists its sheets, its
# other parts and its named ranges, a few nodes each; the zip holds at most MAX_ENTRIES parts, so 20 nodes for every
# part there could be is room for all of them and for thousands of names, and at most a few megabytes held.
MAX_SMALL_PART_NODES = MAX_ENTRIES * 20
# The shared strings and each sheet are read without being held: a string or a cell is built, read when it closes
# and let go, and nothing else is built. So this cap bounds the work on one part, not the memory. It is a
# survey sheet with every one of its 2,000 rows filled across all 200 columns, written as a spreadsheet writes a cell
# (the cell, its value, and its reference, style and type: 5 nodes); the same number is a choices sheet at its 20,000
# rows with 20 columns filled.
MAX_PART_NODES = MAX_ROWS["survey"] * MAX_COLUMNS * 5
# Every part read, together, as the bytes have a cap for one part and one for all: a choices sheet at the cap above,
# a 2,000-row survey of 50 columns and the text of both come to about this. Reading costs time for every node, kept
# or not, so this is what bounds the time one file can take: about a second of one processor, two when every name in
# it is under a namespace as long as a namespace may be.
MAX_TOTAL_NODES = 3_000_000
# What is held at one time from those parts is one shared string or one cell. Plain text is 2 nodes; text formatted in
# runs is some 20 nodes a run, so this is room for about a thousand runs in one cell, far past what anyone types.
MAX_ITEM_NODES = 20_000
# And its characters, text and attribute values together. The most a spreadsheet program lets one cell hold is 32,767
# characters in some and 50,000 in others; a cell written in formatted runs says some of it twice.
MAX_ITEM_CHARS = 100_000
# The same for a part kept whole. A workbook's list of sheets and names, or the relationships of a workbook with as
# many parts as the zip may have, is under 200,000 characters.
MAX_SMALL_PART_CHARS = 1_000_000
# The texts themselves are kept until the sheets are read, some 60 bytes each beside their letters. The largest
# form the row limits allow (22,050 rows over the three sheets), with ten columns of text that never repeats, has
# fewer than this.
MAX_SHARED_STRINGS = 250_000
# The cells kept from one sheet, in characters, counted as they are in the file (a text many cells point at counts
# once for each cell). A survey sheet at its 2,000 rows with labels, hints and messages in five languages and an
# expression or two on every row is some 3,000 characters a row, 6 million in all; a choices sheet at its 20,000 rows
# with a label in five languages is some 400 a row, 8 million. It is also about as much text as the bytes of one part
# can hold without repeating itself, so only text repeated many times over can pass it. A settings sheet is one row
# of a dozen short values, the longest a key or an address of a few hundred characters. The converter's work grows
# with these numbers, which is why they are here.
MAX_SHEET_CHARS = {"survey": 10_000_000, "choices": 10_000_000, "settings": 100_000}
# The cells kept from all the sheets, in bytes as they are held, which is not their size in the file: a text is held
# at one byte a character when all of it is among the first 256 characters, two when any of it is not (a curly quote,
# or a letter of most scripts), four when any is from the far end of Unicode (an emoji), so a part of plain letters
# with one emoji in every cell is held at four times its bytes. All the text the parts' bytes can carry without
# repeating, held at one byte a character, is under this; so is 16 million characters at two, more than the largest
# form above; only text that takes four and nearly fills the file is cut. A text many cells point at counts once for
# each cell here too: it is held once by the reader, but what is made from a cell later is made cell by cell.
MAX_TEXT_BYTES = 32 * 1024 * 1024
# A spreadsheet's XML nests about ten deep; every level open is held.
MAX_XML_DEPTH = 100
# The parser keeps each different element or attribute name it meets until the part is read. A sheet's XML uses a few
# dozen; the whole schema has a few hundred.
MAX_NAMES = 2_000
# The same for namespace prefixes: a sheet declares about ten.
MAX_PREFIXES = 100
# A namespace's name is written in front of every element and attribute name under it, each time one is met, so its
# length multiplies by the size of the part: at this cap a part of nothing but elements takes about twice as long to
# read as with a short one. The ones a spreadsheet uses are under 80 characters, and its element and attribute names
# under 40; the cap is for a namespace's name, its prefix, and an element's or attribute's own name alike.
MAX_NAME_CHARS = 256
# Rows are numbered from 1 to this in every spreadsheet.
LAST_ROW = 1_048_576
# One tag is held by the parser until it ends, read again from its start with every piece that arrives, and its
# attributes are all built at once when it does; a comment is held the same way. (Text is not: it is handed over as it
# comes.) The longest tag a spreadsheet writes lists the cell ranges a rule applies to, some thousands of characters
# when there are hundreds of ranges.
MAX_TAG_BYTES = 64 * 1024

_CHUNK = 64 * 1024                      # bytes unpacked from the zip at a time
# XML handed to the parser at a time. A refusal stops the reading only after what the parser has in hand, and the
# parser does its own work on all of that first (under a long namespace, a tenth of a millisecond for every element),
# so it is handed little at a time and told to read each piece as it comes: left to itself it waits, after a long
# tag, until it has as much again.
_PIECE = 2 * 1024
_REL_TYPE_SHEET = "worksheet"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_CELL_REF = re.compile(r"^([A-Z]{1,3})(\d+)$")

# What the zip reader raises on a file that is not a zip, is cut short, or has been changed: its own errors, a read
# past the end, a number in a header that cannot be a position or a size, a name that is not text, a packed stream
# that does not unpack. Each is the file's fault and is answered with a sentence. (NotImplementedError and
# RuntimeError are how it says "a kind of zip I do not read" and "encrypted".)
_ZIP_FAULTS = (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, ValueError, OverflowError, struct.error,
               zlib.error)
_DAMAGED = "A part of the file is damaged or uses a compression Talus does not read."
_TOO_MANY_NAMES = "A part of the file uses more different names than a spreadsheet's does; it was not read."


class XlsxError(Exception):
    """The file cannot be read as an XLSForm; the message is one sentence for the person who sent it."""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class _Budget:
    """What one file has cost so far, over all its parts."""

    def __init__(self) -> None:
        self.total = 0                      # bytes unpacked
        self.nodes = 0                      # XML nodes read
        self.text = 0                       # bytes of cell text held


def _read_part(zf: zipfile.ZipFile, name: str, budget: _Budget) -> bytearray | None:
    """One part of the zip, unpacked under the caps, or None if there is no such part."""
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.flag_bits & 0x1:
        raise XlsxError("The file is encrypted; save it again without a password.")
    # A spreadsheet's parts are stored as they are or deflated. The zip format has other ways to pack a part, each
    # with its own unpacker and its own ways to fail; none is opened.
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise XlsxError(_DAMAGED)
    out = bytearray()
    try:
        with zf.open(info) as fh:
            while True:
                chunk = fh.read(_CHUNK)
                if not chunk:
                    break
                out += chunk
                budget.total += len(chunk)
                if len(out) > MAX_PART_BYTES or budget.total > MAX_TOTAL_BYTES:
                    raise XlsxError("The file unpacks to more than an XLSForm can be; it was not read.")
    except XlsxError:
        raise
    except (*_ZIP_FAULTS, NotImplementedError, RuntimeError):
        raise XlsxError(_DAMAGED)
    return out                              # as it was filled: a part is up to 10 MiB, and is not copied again


_DECL_ENCODING = re.compile(rb"""^\s*<\?xml[^>]*?encoding\s*=\s*["']([^"']*)["']""", re.IGNORECASE)
_DTD = re.compile(rb"<!(?:doctype|entity)", re.IGNORECASE)
_NOT_UTF8 = "A part of the file is not written in UTF-8, as a spreadsheet's parts are; it was not read."


def _check_text(data: bytes | bytearray) -> None:
    """Refuse a part that is not UTF-8, or that holds a DOCTYPE or an ENTITY, before any of it is parsed."""
    # A spreadsheet writes its parts in UTF-8. Anything else is refused first, so the DOCTYPE check below reads the
    # same characters the parser will: in UTF-16 the bytes of "<!DOCTYPE" are interleaved with zeros and would pass it.
    # The declaration that opens a part names its encoding; it is read to its end ("?>"), wherever in it the name is
    # put.
    body = data[3:] if data.startswith(b"\xef\xbb\xbf") else data
    decl = _DECL_ENCODING.match(body, 0, body.find(b"?>") + 2)
    if b"\x00" in body or (decl and decl.group(1).lower().replace(b"_", b"-") not in (b"utf-8", b"utf8")):
        raise XlsxError(_NOT_UTF8)
    # The whole part must decode. It is decoded a piece at a time and the text thrown away: decoded in one go, a
    # part that is mostly plain letters with one character from the far end of Unicode takes four times its size.
    decoder = codecs.getincrementaldecoder("utf-8")("strict")
    view = memoryview(body)
    try:
        for pos in range(0, len(view), _CHUNK):
            decoder.decode(view[pos:pos + _CHUNK])
        decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        raise XlsxError(_NOT_UTF8)
    if _DTD.search(body):
        raise XlsxError("The file holds XML with a DOCTYPE or entities, which a spreadsheet never needs; it was not read.")


class _Part:
    """One part's XML, read a piece at a time and counted as it is read.

    This is what the XML parser calls as it meets each namespace declaration and each element (`start_ns`, `start`,
    `data`, `end`). It builds nothing of its own: an element the reader has no use for costs a count and is gone. A
    subclass says which elements to keep (`opened` returning True); such an element is built, with everything inside
    it, until it closes, and is then handed to `kept` and let go.

    So what is held at any moment is one kept element, capped in its nodes and in its characters, and what the
    parser itself keeps for the whole part: each different element name, attribute name and namespace prefix it has
    met. Those are counted here and capped, with their lengths, so that they stay within a megabyte or two however
    large the part.

    A part is refused as soon as a cap is passed, within one small piece of where that happens, not after it has
    been read.
    """

    what = "A part of the file"             # how the part is named to the person: "The survey sheet"
    max_nodes = MAX_PART_NODES              # in the part as a whole
    max_kept = MAX_ITEM_NODES               # in one kept element
    max_kept_chars = MAX_ITEM_CHARS         # of text and attribute values in one kept element

    def __init__(self, budget: _Budget) -> None:
        self.budget = budget
        self.limit = min(self.max_nodes, MAX_TOTAL_NODES - budget.nodes)   # this part's cap, or what the file has left
        self.depth = 0                      # of the element now open; the root is 1
        self.nodes = 0
        self._builder: ET.TreeBuilder | None = None     # there while a kept element is being built
        self._kept_depth = 0
        self._kept_from = 0
        self._kept_chars = 0
        self._heard = False                 # the parser handed something over in the piece just read
        self._names: set[str] = set()       # the different element and attribute names met
        self._prefixes: set[str] = set()    # the different namespace prefixes declared

    # --- what a subclass decides ---

    def opened(self, tag: str, attrs: dict[str, str]) -> bool:
        """An element has started, outside anything kept. True keeps it."""
        return False

    def closed(self, tag: str) -> None:
        """An element that was not kept has ended; `self.depth` is still its depth."""

    def kept(self, el: ET.Element) -> None:
        """A kept element has ended and is complete."""

    # --- what the parser calls ---

    def start_ns(self, prefix: str | None, uri: str | None) -> None:
        """A namespace is declared (`xmlns="..."` or `xmlns:p="..."`), before the element that declares it starts."""
        self.nodes += 1
        if self.nodes > self.limit:
            raise XlsxError(self._too_much())
        if len(uri or "") > MAX_NAME_CHARS or len(prefix or "") > MAX_NAME_CHARS:
            raise XlsxError("A part of the file gives a namespace a longer name than any a spreadsheet uses; it was "
                            "not read.")
        self._prefixes.add(prefix or "")
        if len(self._prefixes) > MAX_PREFIXES:
            raise XlsxError(_TOO_MANY_NAMES)

    def _too_much(self) -> str:
        return (f"{self.what} holds far more than an XLSForm does; copy only the form's rows into a new workbook and "
                "import that.")

    def _new_names(self, tag: str, attrs: dict[str, str]) -> None:
        """A name not met before in this part: there may not be too many, and none may be long. The parser gives a
        name as `namespace}name`."""
        if len(self._names) > MAX_NAMES:
            raise XlsxError(_TOO_MANY_NAMES)
        longest = 2 * MAX_NAME_CHARS + 1
        if len(tag) > longest or any(len(a) > longest for a in attrs):
            raise XlsxError("A part of the file gives an element or an attribute a longer name than any a "
                            "spreadsheet uses; it was not read.")

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        self._heard = True
        self.depth += 1
        self.nodes += 1 + len(attrs)
        if self.nodes > self.limit:
            raise XlsxError(self._too_much())
        names = self._names
        known = len(names)
        names.add(tag)
        if attrs:
            names.update(attrs)
        if len(names) != known:
            self._new_names(tag, attrs)
        if self.depth > MAX_XML_DEPTH:
            raise XlsxError("A part of the file is nested deeper than a spreadsheet writes; it was not read.")
        if self._builder is None:
            if not self.opened(tag, attrs):
                return
            self._builder, self._kept_depth, self._kept_from = ET.TreeBuilder(), self.depth, self.nodes
            self._kept_chars = 0
        elif self.nodes - self._kept_from > self.max_kept:
            raise XlsxError("One cell of the workbook is formatted in more pieces than Talus reads; clear the "
                            "formatting of the form's cells and save it again.")
        if attrs:
            self._keeping(sum(map(len, attrs.values())))
        self._builder.start(tag, attrs)

    def _keeping(self, chars: int) -> None:
        """So many more characters are about to be held in the kept element."""
        self._kept_chars += chars
        if self._kept_chars > self.max_kept_chars:
            raise XlsxError(self._too_long())

    def _too_long(self) -> str:
        return ("One cell of the workbook holds more text than a spreadsheet's cell can; shorten it, or copy only the "
                "form's rows into a new workbook, and import that.")

    def data(self, text: str) -> None:
        self._heard = True
        if self._builder is not None:
            self._keeping(len(text))
            self._builder.data(text)

    def end(self, tag: str) -> None:
        self._heard = True
        if self._builder is None:
            self.closed(tag)
        else:
            self._builder.end(tag)
            if self.depth == self._kept_depth:
                el, self._builder = self._builder.close(), None
                self.kept(el)
        self.depth -= 1

    # --- reading ---

    def read(self, data: bytes | bytearray) -> None:
        _check_text(data)
        parser = ET.XMLParser(target=self)
        read_now = getattr(parser, "flush", None)       # not there in an interpreter older than the parser's waiting
        unbroken = 0
        try:
            for pos in range(0, len(data), _PIECE):
                self._heard = False
                parser.feed(data[pos:pos + _PIECE])
                if read_now is not None:
                    read_now()
                # Pieces in which the parser hands nothing over are one tag, or one comment, still going on.
                unbroken = 0 if self._heard else unbroken + _PIECE
                if unbroken > MAX_TAG_BYTES:
                    raise XlsxError("A part of the file holds one item larger than a spreadsheet writes; it was not "
                                    "read.")
            parser.close()                  # the end of the part: an element left open is an error here
            self.budget.nodes += self.nodes
        except (ET.ParseError, ValueError, LookupError):
            # not well-formed; or an encoding the parser will not read, should one ever get past the check above
            raise XlsxError("A part of the file is not well-formed XML; open it in a spreadsheet and save it again.")


class _Whole(_Part):
    """A small part kept whole: the workbook, or its relationships."""

    what = "The workbook's list of sheets"
    max_nodes = max_kept = MAX_SMALL_PART_NODES
    max_kept_chars = MAX_SMALL_PART_CHARS

    def _too_long(self) -> str:
        return self._too_much()

    def __init__(self, budget: _Budget) -> None:
        super().__init__(budget)
        self.root: ET.Element | None = None

    def opened(self, tag: str, attrs: dict[str, str]) -> bool:
        return True                         # the root, and with it everything

    def kept(self, el: ET.Element) -> None:
        self.root = el


def _tree(data: bytes | bytearray, budget: _Budget) -> ET.Element:
    part = _Whole(budget)
    part.read(data)
    if part.root is None:        # not reached: a part with no element is not well-formed, and was refused above
        raise XlsxError("A part of the file is not well-formed XML; open it in a spreadsheet and save it again.")
    return part.root


_LONG_TEXT = 256                # characters; a shared string this long is trimmed and measured once, not per cell
_STR_HEADER = sys.getsizeof("\U00010000") - 4      # what any text costs before its characters


def _held_bytes(text: str) -> int:
    """About what the text's characters take to hold: its length times one, two or four bytes. The interpreter knows
    which (it is how it stores the text), so the text is not read again to find out."""
    return max(len(text), sys.getsizeof(text) - _STR_HEADER)


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _text_of(el: ET.Element) -> str:
    """The text of a shared string or an inline string: its `<t>` parts, leaving out phonetic runs (`<rPh>`)."""
    parts: list[str] = []
    for child in el:
        tag = _local(child.tag)
        if tag == "t":
            parts.append(child.text or "")
        elif tag == "r":
            for t in child:
                if _local(t.tag) == "t":
                    parts.append(t.text or "")
    return "".join(parts)


class _SharedStrings(_Part):
    """The workbook's shared strings in order: the `<si>` children of the part's root, each kept only until it
    closes."""

    what = "The workbook's shared text"

    def __init__(self, budget: _Budget) -> None:
        super().__init__(budget)
        self.texts: list[str] = []

    def opened(self, tag: str, attrs: dict[str, str]) -> bool:
        return self.depth == 2 and _local(tag) == "si"

    def kept(self, el: ET.Element) -> None:
        self.texts.append(_text_of(el))
        if len(self.texts) > MAX_SHARED_STRINGS:
            raise XlsxError("The workbook holds more distinct texts than an XLSForm does; copy only the form's rows "
                            "into a new workbook and import that.")


def _shared_strings(data: bytes | bytearray | None, budget: _Budget) -> list[str]:
    if data is None:
        return []
    part = _SharedStrings(budget)
    part.read(data)
    return part.texts


def _cell_value(c: ET.Element, shared: list[str]) -> str:
    """A cell's stored value as text. `<f>` (the formula) is skipped on purpose."""
    kind = c.get("t", "n")
    if kind == "inlineStr":
        for child in c:
            if _local(child.tag) == "is":
                return _text_of(child)
        return ""
    v = None
    for child in c:
        if _local(child.tag) == "v":
            v = child.text or ""
            break
    if v is None:
        return ""
    if kind == "s":
        try:
            i = int(v)
        except ValueError:
            return ""
        return shared[i] if 0 <= i < len(shared) else ""
    if kind == "b":
        return "true" if v.strip() == "1" else "false"
    if kind == "e":
        return ""
    return v


class _Sheet(_Part):
    """A sheet's rows: the `<row>` children of its first `<sheetData>`, and in each the `<c>` children, which are its
    cells. A cell is kept only until it closes, so memory follows the rows kept and not the size of the sheet."""

    def __init__(self, shared: list[str], sheet: str, budget: _Budget) -> None:
        super().__init__(budget)
        self.what = f"The {sheet} sheet"
        self.shared, self.sheet = shared, sheet
        self.rows: list[tuple[int, list[str]]] = []
        self._seen_data = self._in_data = self._in_row = False
        self._rnum, self._next_row, self._next_col = 0, 1, 0
        self._cells: dict[int, str] = {}
        self._chars = 0                                 # of the cells kept so far
        self._long: dict[int, tuple[str, int]] = {}     # a long shared string: (trimmed, bytes held), worked out once

    def opened(self, tag: str, attrs: dict[str, str]) -> bool:
        depth = self.depth
        if depth == 4:
            return self._in_row and _local(tag) == "c"
        if depth == 3:
            if self._in_data and _local(tag) == "row":
                self._in_row = True
                self._rnum = self._row_number(attrs.get("r"))
                self._next_row = self._rnum + 1
                self._cells, self._next_col = {}, 0
        elif depth == 2 and not self._seen_data and _local(tag) == "sheetData":
            self._seen_data = self._in_data = True
        return False

    def _row_number(self, written: str | None) -> int:
        """The row's number as the spreadsheet shows it: the one written on it when that is a row number a
        spreadsheet has, and otherwise the number after the row before. The number is only ever reported to the
        person, so a file's word for it is taken no further than that: thousands of digits are not a row number."""
        number = self._next_row
        if written:
            try:
                given = int(written)
            except ValueError:
                given = 0
            if 1 <= given <= LAST_ROW:
                number = given
        if number > LAST_ROW:
            raise XlsxError(f"The {self.sheet} sheet has a row after the last row a spreadsheet has; it was not read.")
        return number

    def _trimmed(self, text: str, shared: bool) -> tuple[str, int]:
        """The cell's text without the space around it, and the bytes it takes to hold. Everything that uses a cell
        trims it first, so it is done here, once: a text that many cells point at is then one text, where trimming it
        cell by cell would make a copy for each (ten thousand characters, twenty thousand rows, two hundred
        columns)."""
        if shared and len(text) >= _LONG_TEXT:
            # the shared strings are all still held, so the identity of one names it for as long as this sheet is read
            done = self._long.get(id(text))
            if done is None:
                trimmed = text.strip()
                done = self._long[id(text)] = (trimmed, _held_bytes(trimmed))
            return done
        trimmed = text.strip()              # short: a copy of it is no more than a cell written out in full would be
        return trimmed, _held_bytes(trimmed)

    def kept(self, c: ET.Element) -> None:
        sheet = self.sheet
        ref = c.get("r") or ""
        m = _CELL_REF.match(ref)
        col = _col_index(m.group(1)) if m else self._next_col
        self._next_col = col + 1
        if col >= MAX_COLUMNS:
            raise XlsxError(f"The {sheet} sheet has more than {MAX_COLUMNS} columns.")
        val = _cell_value(c, self.shared)
        if len(val) > MAX_CELL_CHARS:
            raise XlsxError(f"A cell in row {self._rnum} of the {sheet} sheet holds more than {MAX_CELL_CHARS} "
                            "characters.")
        if val != "":
            self._chars += len(val)
            if self._chars > MAX_SHEET_CHARS[sheet]:
                raise XlsxError(f"The {sheet} sheet holds more text than an XLSForm does (over "
                                f"{MAX_SHEET_CHARS[sheet]:,} characters); shorten or remove long text that is "
                                "repeated down the sheet and import it again.")
            # A cell that is only space is kept, as an empty text: the row still counts as a row, as it did.
            self._cells[col], held = self._trimmed(val, c.get("t") == "s")
            self.budget.text += held
            if self.budget.text > MAX_TEXT_BYTES:
                raise XlsxError("The form's sheets hold more text than Talus reads in one form; shorten or remove "
                                "long text, above all text with emoji or other unusual characters, and import it "
                                "again.")

    def closed(self, tag: str) -> None:
        if self.depth == 3:
            if self._in_row:
                self._in_row = False
                cells = self._cells
                if cells:
                    width = max(cells) + 1
                    self.rows.append((self._rnum, [cells.get(i, "") for i in range(width)]))
                    if len(self.rows) > MAX_ROWS[self.sheet]:
                        raise XlsxError(f"The {self.sheet} sheet has more than {MAX_ROWS[self.sheet]} rows.")
        elif self.depth == 2:
            self._in_data = False           # only the sheet's first sheetData holds its rows


def _sheet_rows(data: bytes | bytearray, shared: list[str], sheet: str,
                budget: _Budget) -> list[tuple[int, list[str]]]:
    """[(row number as the spreadsheet shows it, [cell text by column, trimmed])], empty rows left out."""
    part = _Sheet(shared, sheet, budget)
    part.read(data)
    return part.rows


def _sheet_paths(zf: zipfile.ZipFile, budget: _Budget) -> dict[str, str]:
    """Where in the zip each of the form's sheets is, by lower-case sheet name, from the workbook and its
    relationships. The two parts are held only while this runs."""
    no_workbook = "The file is not an .xlsx spreadsheet (it has no workbook)."
    names = set(zf.namelist())
    if "xl/workbook.xml" not in names or "xl/_rels/workbook.xml.rels" not in names:
        raise XlsxError(no_workbook)

    def small(part: str) -> ET.Element:
        # One at a time, in a scope of its own: the first part's bytes are let go before the second is unpacked.
        raw = _read_part(zf, part, budget)
        if raw is None:
            raise XlsxError(no_workbook)
        return _tree(raw, budget)

    wb, rels = small("xl/workbook.xml"), small("xl/_rels/workbook.xml.rels")

    targets: dict[str, str] = {}
    for rel in rels:
        if _local(rel.tag) != "Relationship":
            continue
        if (rel.get("Type") or "").rsplit("/", 1)[-1] != _REL_TYPE_SHEET or rel.get("TargetMode") == "External":
            continue
        rid, target = rel.get("Id"), rel.get("Target") or ""
        if not rid or not target:
            continue
        # a name inside the zip, relative to xl/ unless it starts at the root; never a path on disk
        path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
        if path.startswith("../") or path.startswith("/"):
            continue
        targets[rid] = path

    by_name: dict[str, str] = {}
    sheets_el = next((el for el in wb if _local(el.tag) == "sheets"), None)
    for s in sheets_el if sheets_el is not None else []:
        name = (s.get("name") or "").strip().lower()
        rid = next((v for k, v in s.attrib.items() if _local(k) == "id"), None)
        if name in SHEETS and name not in by_name and rid in targets:
            by_name[name] = targets[rid]
    return by_name


def read_xlsform(data: bytes) -> dict[str, list[tuple[int, list[str]]]]:
    """The survey, choices and settings sheets of an XLSForm, by lower-case sheet name, as rows of cell text with the
    space around each text trimmed. A missing choices or settings sheet is an empty list; a missing survey sheet is
    refused."""
    if not data:
        raise XlsxError("The file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise XlsxError(f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB; an XLSForm is far smaller.")
    if data.startswith(_OLE_MAGIC):
        raise XlsxError("This is an older Excel file (.xls) or a password-protected one; save it as an .xlsx "
                        "without a password.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except NotImplementedError:             # a zip that says it needs a later reader than this one
        raise XlsxError("The file is damaged or packed in a way Talus does not read; open it in a spreadsheet and "
                        "save it again.")
    except _ZIP_FAULTS:
        raise XlsxError("The file is not an .xlsx spreadsheet.")
    with zf:
        if len(zf.infolist()) > MAX_ENTRIES:
            raise XlsxError("The file holds more parts than a spreadsheet does; it was not read.")
        budget = _Budget()
        by_name = _sheet_paths(zf, budget)
        if "survey" not in by_name:
            raise XlsxError("The spreadsheet has no sheet named survey, so it is not an XLSForm.")

        shared = _shared_strings(_read_part(zf, "xl/sharedStrings.xml", budget), budget)

        out: dict[str, list[tuple[int, list[str]]]] = {}
        for name in SHEETS:
            if name not in by_name:
                out[name] = []
                continue
            raw = _read_part(zf, by_name[name], budget)
            if raw is None:
                raise XlsxError(f"The {name} sheet is listed in the workbook but missing from the file.")
            out[name] = _sheet_rows(raw, shared, name, budget)
            del raw                         # let go before the next sheet is unpacked
        return out
