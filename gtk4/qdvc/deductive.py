"""Changes to what is defined beforehand and applied on deductive layers
(Deductive.swift): protocols and their segments, a priori codes and their
evidence, links from open and theorising codes, Framework Matrix summaries.
"""

from __future__ import annotations

from typing import Optional

from . import textfold
from .records import (
    AprioriCode, CodeLink, CodePalette, Evidence, Keys, ProtocolItem, RuleError, Stamp, StudyProtocol,
)


class DeductiveMixin:
    # Protocols --------------------------------------------------------------

    def add_protocol(self, title: str) -> str:
        key = self.new_key(Keys.study_protocol)
        t = textfold.trim(title)
        self.protocols[key] = StudyProtocol(key=key, title=t or "New Protocol")
        return key

    def update_protocol(self, pr: StudyProtocol) -> None:
        """Changes a protocol's title, description and its items' wording or
        order; adding or dropping items this way is refused."""
        old = self.protocols.get(pr.key)
        if old is None:
            return
        if {i.key for i in old.items} != {i.key for i in pr.items}:
            raise RuleError("Add and delete protocol items one at a time.")
        self.protocols[pr.key] = pr

    def add_protocol_item(self, protocol_key: str, label: str, text: str = "") -> Optional[str]:
        pr = self.protocols.get(protocol_key)
        if pr is None:
            return None
        key = self.new_key(Keys.protocol_item)
        l = textfold.trim(label)
        pr.items.append(ProtocolItem(key, l or f"Item {len(pr.items) + 1}", text))
        return key

    def delete_protocol_item(self, item: str) -> None:
        found = self.protocol_item(item)
        if found is None:
            return
        pk = found[0]
        pr = self.protocols[pk]
        pr.items = [i for i in pr.items if i.key != item]
        for L in self.layers:
            for k in [s.key for s in L.all_selections if s.segment is not None and s.segment.item == item]:
                self.delete_selection(k)
        self.drop_framework_columns({item})

    def delete_protocol(self, key: str) -> None:
        pr = self.protocols.get(key)
        if pr is None:
            return
        items = {i.key for i in pr.items}
        for L in self.layers:
            for s in [s for s in L.all_selections if s.segment is not None and s.segment.item in items]:
                self.delete_selection(s.key)
            for file in [f for f, p in L.protocols.items() if p == key]:
                del L.protocols[file]
        self.drop_framework_columns(items)
        del self.protocols[key]

    def set_protocol(self, protocol_key: Optional[str], layer: str, file: str) -> None:
        li = self.layer_index(layer)
        if li is None:
            raise RuleError("That layer no longer exists.")
        L = self.layers[li]
        if not L.is_deductive:
            raise RuleError(f"{L.name} is an inductive layer: protocols belong to deductive layers.")
        if protocol_key is not None and protocol_key not in self.protocols:
            raise RuleError("That protocol no longer exists.")
        if L.protocols.get(file) == protocol_key:
            return
        segments = [s for s in L.selections.get(file, []) if s.segment is not None]
        if segments:
            n = len(segments)
            raise RuleError(f"This file has {n} protocol segment{'' if n == 1 else 's'} in {L.name}. "
                            f"Remove {'it' if n == 1 else 'them'} before changing its protocol.")
        if protocol_key is None:
            L.protocols.pop(file, None)
        else:
            L.protocols[file] = protocol_key

    def check_segment(self, segment, li: int, file: str) -> None:
        L = self.layers[li]
        if not L.is_deductive:
            raise RuleError(f"{L.name} is an inductive layer: protocol segments belong to deductive layers.")
        found = self.protocol_item(segment.item)
        if found is None:
            raise RuleError("That protocol item no longer exists.")
        current = L.protocols.get(file)
        if current is not None and current != found[0]:
            title = self.protocols[current].title if current in self.protocols else "another protocol"
            raise RuleError(f"In {L.name} this file follows {title}; a file follows one protocol per layer.")

    def set_segment(self, selection: str, segment) -> None:
        loc = self.locate_selection(selection)
        if loc is None:
            return
        li, file, si = loc
        L = self.layers[li]
        s = L.selections[file][si]
        if segment is not None:
            if s.irrelevant:
                raise RuleError("Irrelevant text can't be a protocol segment.")
            if L.apriori_codes_for(selection):
                raise RuleError("This selection is evidence for a priori codes, so it can't be a protocol segment. "
                                "Make a separate selection.")
            self.check_segment(segment, li, file)
            if file not in L.protocols:
                found = self.protocol_item(segment.item)
                if found:
                    L.protocols[file] = found[0]
        s.segment = segment

    # A priori codes ---------------------------------------------------------

    def add_apriori_code(self, name: str, by: str = "") -> str:
        trimmed = textfold.trim(name)
        if not trimmed:
            raise RuleError("A code needs a name.")
        key = self.new_key(Keys.apriori_code)
        colour = CodePalette.next(c.colour for c in self.apriori_codes.values())
        self.apriori_codes[key] = AprioriCode(key=key, name=trimmed, colour=colour, by=by, created=Stamp.now())
        return key

    def apriori_code_named(self, name: str) -> Optional[AprioriCode]:
        n = textfold.trim(name)
        for c in self.apriori_codes.values():
            if textfold.same_name(c.name, n):
                return c
        return None

    def update_apriori_code(self, code: AprioriCode) -> None:
        if code.key not in self.apriori_codes:
            return
        if not textfold.trim(code.name):
            raise RuleError("A code needs a name.")
        self.apriori_codes[code.key] = code

    def delete_apriori_code(self, key: str) -> None:
        self.apriori_codes.pop(key, None)
        for L in self.layers:
            L.apriori_evidence.pop(key, None)
            for c in L.codes.values():
                if any(l.apriori_code == key for l in c.links):
                    c.links = [l for l in c.links if l.apriori_code != key]
        self.drop_framework_columns({key})

    def apriori_evidence_of(self, code: str) -> list:
        """(layer key, Evidence) for an a priori code, in layer order."""
        return [(L.key, e) for L in self.layers for e in L.apriori_evidence.get(code, [])]

    def protocol_item_number(self, item: str) -> Optional[int]:
        found = self.protocol_item(item)
        if found is None:
            return None
        for i, it in enumerate(self.protocols[found[0]].items):
            if it.key == item:
                return i + 1
        return None

    def apriori_evidence_problem(self, code: str, selection: str) -> Optional[str]:
        apc = self.apriori_codes.get(code)
        if apc is None:
            return "That code no longer exists."
        loc = self.locate_selection(selection)
        if loc is None:
            return "That selection no longer exists."
        li, file, si = loc
        L = self.layers[li]
        s = L.selections[file][si]
        if not L.is_deductive:
            return "A priori codes are applied on deductive layers."
        if s.irrelevant:
            return "Irrelevant text can't be evidence."
        if s.segment is not None:
            return f"This selection is a protocol segment; make a separate selection for {apc.name}."
        if any(e.target == selection for e in L.apriori_evidence.get(code, [])):
            return f"That is already evidence for {apc.name}."
        return None

    def add_apriori_evidence(self, code: str, selection: str, memo: str = "") -> None:
        problem = self.apriori_evidence_problem(code, selection)
        if problem:
            raise RuleError(problem)
        loc = self.locate_selection(selection)
        if loc is None:
            return
        self.layers[loc[0]].apriori_evidence.setdefault(code, []).append(Evidence(selection, memo))

    def remove_apriori_evidence(self, code: str, selection: str) -> None:
        loc = self.locate_selection(selection)
        if loc is None:
            return
        L = self.layers[loc[0]]
        if code not in L.apriori_evidence:
            return
        L.apriori_evidence[code] = [e for e in L.apriori_evidence[code] if e.target != selection]
        if not L.apriori_evidence[code]:
            del L.apriori_evidence[code]

    def set_apriori_memo(self, code: str, selection: str, memo: str) -> None:
        loc = self.locate_selection(selection)
        if loc is None:
            return
        for e in self.layers[loc[0]].apriori_evidence.get(code, []):
            if e.target == selection:
                e.memo = memo
                return

    # Links to a priori codes ------------------------------------------------

    def add_link(self, code_key: str, apriori_key: str, type, memo: str = "") -> str:
        c = self.code(code_key)
        if c is None:
            raise RuleError("That code no longer exists.")
        apc = self.apriori_codes.get(apriori_key)
        if apc is None:
            raise RuleError("That a priori code no longer exists.")
        if any(l.apriori_code == apriori_key for l in c.links):
            raise RuleError(f"{c.name} is already linked to {apc.name}.")
        key = self.new_key(Keys.link)
        c.links.append(CodeLink(key, apriori_key, type, memo))
        return key

    def update_link(self, link: CodeLink, code_key: str) -> None:
        c = self.code(code_key)
        if c is None:
            return
        for l in c.links:
            if l.key == link.key:
                l.type = link.type
                l.memo = link.memo
                return

    def delete_link(self, key: str, code_key: str) -> None:
        c = self.code(code_key)
        if c is not None:
            c.links = [l for l in c.links if l.key != key]

    # Framework Matrix -------------------------------------------------------

    def set_framework_summary(self, text: str, layer: str, row: str, column: str) -> None:
        li = self.layer_index(layer)
        if li is None:
            raise RuleError("That layer no longer exists.")
        L = self.layers[li]
        if not L.is_deductive:
            raise RuleError(f"{L.name} is an inductive layer: the Framework Matrix belongs to deductive layers.")
        if not textfold.trim(text):
            cells = L.framework.get(row)
            if cells is not None:
                cells.pop(column, None)
                if not cells:
                    del L.framework[row]
        else:
            L.framework.setdefault(row, {})[column] = text

    def drop_framework_columns(self, columns: set) -> None:
        if not columns:
            return
        for L in self.layers:
            for row in list(L.framework):
                for c in columns:
                    L.framework[row].pop(c, None)
                if not L.framework[row]:
                    del L.framework[row]
