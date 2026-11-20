"""Every change to a project and its rules (Editing.swift).

Every change goes through these methods, so the rules hold whatever the
interface does:

- selections and codes exist in exactly one layer;
- a project always has at least one deductive and one inductive layer;
  a layer's kind can change only while nothing is coded in it;
- open and theorising codes exist only in inductive layers; a priori code
  evidence, protocol segments, the protocol each file follows and
  Framework Matrix summaries only in deductive layers;
- in a layer, no irrelevant selection overlaps any other selection that is
  not irrelevant (so irrelevant text is never evidence);
- open codes have selections as evidence; theorising codes have codes of
  their own layer, with no cycles;
- a selection on a deductive layer is evidence for a priori codes or a
  protocol segment, never both; a segment belongs to an item of the
  protocol its file follows in that layer;
- moving anything to another layer (of the same kind) moves everything
  linked to it.
"""

from __future__ import annotations

from typing import Optional

from . import textfold
from .records import (
    AttributeSheetTarget, CodeKind, CodePalette, CodeSelection, CodingLayer, CodingStatus, EmpiricalFile, Evidence,
    FileKind, Interrelation, Keys, LayerComponent, LayerKind, QDACode, ResponseSheet, RuleError, SheetCompleteness,
    Stamp, TextSpan, selection_order,
)


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


class EditingMixin:
    # Files ------------------------------------------------------------------

    def add_file(self, path: str, kind: FileKind, title: str = "", fingerprint: str = "") -> str:
        key = self.new_key(Keys.file)
        self.files[key] = EmpiricalFile(key=key, path=path, kind=kind, title=title, fingerprint=fingerprint,
                                        added=Stamp.day())
        return key

    def remove_file(self, key: str) -> None:
        """Removes a file from the catalogue, with its selections in every
        layer (and their evidence links), its speaker map and its response
        sheets. The full-text itself is never touched."""
        self.files.pop(key, None)
        for i, layer in enumerate(self.layers):
            gone = [s.key for s in layer.selections.pop(key, [])]
            for k in gone:
                self._unlink_selection(k, i)
            layer.protocols.pop(key, None)
            layer.framework.pop(key, None)
        self.speaker_maps.pop(key, None)
        for rid in [r for r in self.responses if r.target == key]:
            del self.responses[rid]

    def file_at(self, path: str) -> Optional[EmpiricalFile]:
        for f in self.files.values():
            if f.path == path:
                return f
        return None

    # Layers -----------------------------------------------------------------

    def add_layer(self, name: str, kind: LayerKind, researcher: str = "") -> str:
        key = self.new_key(Keys.layer)
        self.layers.append(CodingLayer(key=key, kind=kind, name=name, researcher=researcher))
        return key

    def delete_layer(self, key: str) -> None:
        i = self.layer_index(key)
        if i is None:
            return
        kind = self.layers[i].kind
        if sum(1 for l in self.layers if l.kind is kind) <= 1:
            raise RuleError(f"A project needs at least one {kind.label.lower()} layer.")
        codes = set(self.layers[i].codes)
        del self.layers[i]
        for rid in [r for r in self.responses if r.target in codes]:
            del self.responses[rid]

    def set_layer_kind(self, key: str, kind: LayerKind) -> None:
        i = self.layer_index(key)
        if i is None or self.layers[i].kind is kind:
            return
        layer = self.layers[i]
        if not layer.is_empty:
            raise RuleError(f"{layer.name} has coding in it, so it stays {layer.kind.label.lower()}.")
        old = layer.kind
        if sum(1 for l in self.layers if l.kind is old) <= 1:
            raise RuleError(f"{layer.name} is the only {old.label.lower()} layer; a project needs one.")
        layer.kind = kind

    def move_layer(self, key: str, index: int) -> None:
        i = self.layer_index(key)
        if i is None:
            return
        layer = self.layers.pop(i)
        self.layers.insert(max(0, min(index, len(self.layers))), layer)

    # Selections -------------------------------------------------------------

    def conflicts(self, layer: str, file: str, spans, irrelevant: bool, excluding: Optional[str] = None) -> list:
        """Selections a new selection over ``spans`` would break the rules with."""
        l = self.layer(layer)
        if l is None:
            return []
        return [s for s in l.selections.get(file, [])
                if s.key != excluding and s.irrelevant != irrelevant and s.overlaps_spans(spans)]

    def add_selection(self, layer: str, file: str, spans, quote: str = "", irrelevant: bool = False,
                      segment=None, by: str = "") -> str:
        """Adds a selection. Irrelevant selections merge with irrelevant ones
        they overlap or touch; an exact duplicate (not irrelevant) returns the
        existing one. A protocol segment needs a deductive layer and an item
        of the file's protocol there (which the file starts following)."""
        li = self.layer_index(layer)
        if li is None:
            raise RuleError("That layer no longer exists.")
        if file not in self.files:
            raise RuleError("That file is no longer in the project.")
        spans = TextSpan.normalised(spans)
        if not spans:
            raise RuleError("Select some text first.")
        if segment is not None:
            if irrelevant:
                raise RuleError("Irrelevant text can't be a protocol segment.")
            self.check_segment(segment, li, file)

        clashes = self.conflicts(layer, file, spans, irrelevant)
        if clashes:
            if irrelevant:
                n = len(clashes)
                what = "1 selection" if n == 1 else f"{n} selections"
                raise RuleError(f"Part of this text is already selected ({what}), so it can't be marked irrelevant. "
                                "Remove or shrink those selections first.")
            raise RuleError("Part of this text is marked irrelevant in this layer, so it can't be selected as "
                            "evidence. Unmark it first.")

        L = self.layers[li]
        lst = L.selections.get(file, [])
        quote_text = quote if self.settings.store_quotes else ""
        if not irrelevant:
            for s in lst:
                if not s.irrelevant and s.spans == spans and s.segment == segment:
                    return s.key
        if irrelevant:
            touching = [s for s in lst if s.irrelevant and any(a.touches(b) for a in s.spans for b in spans)]
            if touching:
                keep = min(touching, key=lambda s: s.created)
                merged = TextSpan.normalised([sp for s in touching for sp in s.spans] + list(spans))
                gone = {s.key for s in touching}
                lst = [s for s in lst if s.key not in gone]
                s = keep.clone()
                s.spans = merged
                s.quote = ""
                lst.append(s)
                L.selections[file] = sorted(lst, key=selection_order)
                return s.key
        key = self.new_key(Keys.selection)
        lst = list(lst)
        lst.append(CodeSelection(key=key, file_key=file, spans=spans, quote="" if irrelevant else quote_text,
                                 irrelevant=irrelevant, segment=segment, by=by, created=Stamp.now()))
        L.selections[file] = sorted(lst, key=selection_order)
        if segment is not None and file not in L.protocols:
            found = self.protocol_item(segment.item)
            if found:
                L.protocols[file] = found[0]
        f = self.files.get(file)
        if f is not None and f.status is CodingStatus.NOT_STARTED:
            f.status = CodingStatus.IN_PROGRESS
        return key

    def resize_selection(self, key: str, spans, quote: str = "") -> None:
        loc = self.locate_selection(key)
        if loc is None:
            return
        li, file, si = loc
        spans = TextSpan.normalised(spans)
        if not spans:
            raise RuleError("Select some text first.")
        L = self.layers[li]
        s = L.selections[file][si]
        if self.conflicts(L.key, file, spans, s.irrelevant, excluding=key):
            raise RuleError("The new range overlaps selected text, which can't be irrelevant." if s.irrelevant
                            else "The new range overlaps text marked irrelevant in this layer.")
        s.spans = spans
        s.quote = quote if (self.settings.store_quotes and not s.irrelevant) else ""
        L.selections[file].sort(key=selection_order)

    def set_irrelevant(self, key: str, irrelevant: bool) -> None:
        loc = self.locate_selection(key)
        if loc is None:
            return
        li, file, si = loc
        L = self.layers[li]
        s = L.selections[file][si]
        if s.irrelevant == irrelevant:
            return
        if irrelevant:
            names = [c.name for c in L.codes.values() if c.has_evidence(key)]
            names += [self.apriori_codes[a].name for a in L.apriori_codes_for(key) if a in self.apriori_codes]
            if names:
                which = "that code" if len(names) == 1 else "those codes"
                raise RuleError(f"This selection is evidence for {', '.join(sorted(names))}, so it can't be marked "
                                f"irrelevant. Remove it from {which} first.")
            if s.segment is not None:
                raise RuleError("This selection is a protocol segment, so it can't be marked irrelevant.")
        if self.conflicts(L.key, file, s.spans, irrelevant, excluding=key):
            raise RuleError("This selection overlaps other selections, so it can't be marked irrelevant." if irrelevant
                            else "This selection overlaps text marked irrelevant.")
        s.irrelevant = irrelevant
        if irrelevant:
            s.quote = ""

    def delete_selection(self, key: str) -> None:
        loc = self.locate_selection(key)
        if loc is None:
            return
        li, file, si = loc
        L = self.layers[li]
        del L.selections[file][si]
        if not L.selections[file]:
            del L.selections[file]
        self._unlink_selection(key, li)

    def _unlink_selection(self, key: str, li: int) -> None:
        L = self.layers[li]
        for c in L.codes.values():
            if c.has_evidence(key) or any(key in x.members for x in c.interrelations):
                c.evidence = [e for e in c.evidence if e.target != key]
                for x in c.interrelations:
                    x.members = [m for m in x.members if m != key]
        for apc in L.apriori_codes_for(key):
            L.apriori_evidence[apc] = [e for e in L.apriori_evidence[apc] if e.target != key]
            if not L.apriori_evidence[apc]:
                del L.apriori_evidence[apc]

    def locate_selection(self, key: str):
        """(layer index, file key, index in the file's list), or None."""
        for li, layer in enumerate(self.layers):
            for file, lst in layer.selections.items():
                for si, s in enumerate(lst):
                    if s.key == key:
                        return li, file, si
        return None

    # Codes ------------------------------------------------------------------

    def add_code(self, layer: str, kind: CodeKind, name: str, by: str = "") -> str:
        li = self.layer_index(layer)
        if li is None:
            raise RuleError("That layer no longer exists.")
        L = self.layers[li]
        if not L.is_inductive:
            raise RuleError(f"{L.name} is a deductive layer: open and theorising codes belong to inductive layers.")
        trimmed = textfold.trim(name)
        if not trimmed:
            raise RuleError("A code needs a name.")
        key = self.new_key(Keys.code)
        colour = CodePalette.next(c.colour for c in L.codes.values())
        L.codes[key] = QDACode(key=key, kind=kind, name=trimmed, colour=colour, by=by, created=Stamp.now())
        return key

    def code_named(self, name: str, layer: str) -> Optional[QDACode]:
        n = textfold.trim(name)
        L = self.layer(layer)
        if L is None:
            return None
        for c in L.codes.values():
            if textfold.same_name(c.name, n):
                return c
        return None

    def update_code(self, code: QDACode) -> None:
        for L in self.layers:
            if code.key in L.codes:
                L.codes[code.key] = code
                return

    def _code_layer(self, key: str) -> Optional[CodingLayer]:
        for L in self.layers:
            if key in L.codes:
                return L
        return None

    def delete_code(self, key: str) -> None:
        L = self._code_layer(key)
        if L is None:
            return
        del L.codes[key]
        for c in L.codes.values():
            if c.has_evidence(key) or any(key in x.members for x in c.interrelations):
                c.evidence = [e for e in c.evidence if e.target != key]
                for x in c.interrelations:
                    x.members = [m for m in x.members if m != key]
        for rid in [r for r in self.responses if r.target == key]:
            del self.responses[rid]

    def evidence_problem(self, code_key: str, target: str) -> Optional[str]:
        L = self._code_layer(code_key)
        if L is None:
            return "That code no longer exists."
        code = L.codes[code_key]
        if code.has_evidence(target):
            return f"That is already evidence for {code.name}."
        if code.kind is CodeKind.OPEN:
            s = L.selection(target)
            if s is None:
                if target in L.codes:
                    return (f"Open codes are evidenced by selections; make {code.name} a theorising code to build it "
                            "from codes.")
                return "Evidence must be in the same layer as the code."
            if s.irrelevant:
                return "Irrelevant text can't be evidence."
        else:
            child = L.codes.get(target)
            if child is None:
                if L.selection(target) is not None:
                    return "Theorising codes are evidenced by codes, not selections."
                return "Evidence must be in the same layer as the code."
            if child.key == code.key:
                return "A code can't be evidence for itself."
            if self.reaches(child.key, code.key, L):
                return f"{child.name} already builds on {code.name}, so this would make a loop."
        return None

    @staticmethod
    def reaches(start: str, to: str, layer: CodingLayer) -> bool:
        stack = [start]
        seen = set()
        while stack:
            k = stack.pop()
            if k == to:
                return True
            if k in seen:
                continue
            seen.add(k)
            c = layer.codes.get(k)
            if c is None or c.kind is not CodeKind.THEORISING:
                continue
            stack.extend(e.target for e in c.evidence)
        return False

    def add_evidence(self, code_key: str, target: str, memo: str = "") -> None:
        problem = self.evidence_problem(code_key, target)
        if problem:
            raise RuleError(problem)
        L = self._code_layer(code_key)
        if L is not None:
            L.codes[code_key].evidence.append(Evidence(target, memo))

    def remove_evidence(self, code_key: str, target: str) -> None:
        L = self._code_layer(code_key)
        if L is None:
            return
        c = L.codes[code_key]
        c.evidence = [e for e in c.evidence if e.target != target]
        for x in c.interrelations:
            x.members = [m for m in x.members if m != target]

    def set_memo(self, code_key: str, target: str, memo: str) -> None:
        L = self._code_layer(code_key)
        if L is None:
            return
        for e in L.codes[code_key].evidence:
            if e.target == target:
                e.memo = memo
                return

    def set_code_kind(self, code_key: str, kind: CodeKind) -> None:
        L = self._code_layer(code_key)
        if L is None or L.codes[code_key].kind is kind:
            return
        if L.codes[code_key].evidence:
            raise RuleError("Remove the code's evidence before changing its kind.")
        L.codes[code_key].kind = kind

    # Moving between layers --------------------------------------------------

    def component(self, key: str) -> LayerComponent:
        """Everything linked to ``key`` (a selection or code) in its layer."""
        lk = self.layer_key_holding(key)
        layer = self.layer(lk) if lk else None
        if layer is None:
            return LayerComponent()
        selections, codes = set(), set()
        used_by: dict[str, list[str]] = {}
        for c in layer.codes.values():
            for e in c.evidence:
                used_by.setdefault(e.target, []).append(c.key)
        stack = [key]
        while stack:
            k = stack.pop()
            c = layer.codes.get(k)
            if c is not None:
                if k in codes:
                    continue
                codes.add(k)
                stack.extend(e.target for e in c.evidence)
                stack.extend(used_by.get(k, []))
            elif layer.selection(k) is not None:
                if k in selections:
                    continue
                selections.add(k)
                stack.extend(used_by.get(k, []))
        return LayerComponent(selections, codes)

    def move(self, key: str, target: str) -> LayerComponent:
        """Moves ``key`` and everything linked to it to another layer."""
        source = self.layer_key_holding(key)
        fi = self.layer_index(source) if source else None
        if fi is None:
            return LayerComponent()
        ti = self.layer_index(target)
        if ti is None:
            raise RuleError("That layer no longer exists.")
        if source == target:
            return LayerComponent()
        F, T = self.layers[fi], self.layers[ti]
        if F.kind is not T.kind:
            raise RuleError(f"{T.name} is {T.kind.label.lower()} and {F.name} is {F.kind.label.lower()}: coding moves "
                            "only between layers of the same kind.")
        comp = self.component(key)
        moving = [s for lst in F.selections.values() for s in lst if s.key in comp.selections]
        for s in moving:
            clashes = [o for o in T.selections.get(s.file_key, []) if o.irrelevant != s.irrelevant and o.overlaps(s)]
            if clashes:
                title = self.files[s.file_key].display_title if s.file_key in self.files else "a file"
                other = "selected" if s.irrelevant else "irrelevant"
                raise RuleError(f"In {title}, a selection being moved overlaps {other} text in {T.name}. "
                                "Resolve that first.")
            here, there = F.protocols.get(s.file_key), T.protocols.get(s.file_key)
            if s.segment is not None and here and there and here != there:
                title = self.files[s.file_key].display_title if s.file_key in self.files else "a file"
                raise RuleError(f"In {T.name}, {title} follows another protocol, so its protocol segments can't "
                                "move there.")
        for s in moving:
            F.selections[s.file_key] = [o for o in F.selections.get(s.file_key, []) if o.key != s.key]
            if not F.selections[s.file_key]:
                del F.selections[s.file_key]
            lst = list(T.selections.get(s.file_key, []))
            lst.append(s)
            T.selections[s.file_key] = sorted(lst, key=selection_order)
            for apc in F.apriori_codes_for(s.key):
                e = next((x for x in F.apriori_evidence.get(apc, []) if x.target == s.key), None)
                if e is None:
                    continue
                F.apriori_evidence[apc] = [x for x in F.apriori_evidence[apc] if x.target != s.key]
                if not F.apriori_evidence[apc]:
                    del F.apriori_evidence[apc]
                T.apriori_evidence.setdefault(apc, []).append(e)
            if s.segment is not None and s.file_key not in T.protocols and s.file_key in F.protocols:
                T.protocols[s.file_key] = F.protocols[s.file_key]
        for ck in comp.codes:
            c = F.codes.pop(ck, None)
            if c is not None:
                T.codes[ck] = c
        return comp

    # Interrelations ---------------------------------------------------------

    def add_interrelation(self, code_key: str, type: str, members, description: str = "") -> Optional[str]:
        L = self._code_layer(code_key)
        if L is None:
            return None
        key = self.new_key(Keys.interrelation)
        L.codes[code_key].interrelations.append(Interrelation(key, type, list(members), description))
        return key

    # Attribute sheets and responses -----------------------------------------

    def delete_attribute_sheet(self, key: str) -> None:
        sheet = self.attribute_sheets.get(key)
        self.drop_table_columns({q.key for q in sheet.questions} if sheet else set())
        self.attribute_sheets.pop(key, None)
        for f in self.files.values():
            f.attribute_sheets = [a for a in f.attribute_sheets if a != key]
        for i in self.interviewees:
            i.attribute_sheets = [a for a in i.attribute_sheets if a != key]
        for L in self.layers:
            for c in L.codes.values():
                if key in c.attribute_sheets:
                    c.attribute_sheets = [a for a in c.attribute_sheets if a != key]
        for rid in [r for r in self.responses if r.attribute_sheet == key]:
            del self.responses[rid]

    def associate(self, attribute_sheet: str, target: str) -> None:
        sheet = self.attribute_sheets.get(attribute_sheet)
        if sheet is None:
            return
        if target in self.files:
            if AttributeSheetTarget.FILES not in sheet.applies_to:
                raise RuleError(f"{sheet.title} isn't for empirical files.")
            if attribute_sheet not in self.files[target].attribute_sheets:
                self.files[target].attribute_sheets.append(attribute_sheet)
            return
        person = self.interviewee(target)
        if person is not None:
            if AttributeSheetTarget.INTERVIEWEES not in sheet.applies_to:
                raise RuleError(f"{sheet.title} isn't for interviewees.")
            if attribute_sheet not in person.attribute_sheets:
                person.attribute_sheets.append(attribute_sheet)
            return
        code = self.code(target)
        if code is not None:
            needed = AttributeSheetTarget.OPEN_CODES if code.kind is CodeKind.OPEN else AttributeSheetTarget.THEORISING_CODES
            if needed not in sheet.applies_to:
                raise RuleError(f"{sheet.title} isn't for {needed.label.lower()}.")
            if attribute_sheet not in code.attribute_sheets:
                code.attribute_sheets.append(attribute_sheet)

    def dissociate(self, attribute_sheet: str, target: str) -> None:
        if target in self.files:
            f = self.files[target]
            f.attribute_sheets = [a for a in f.attribute_sheets if a != attribute_sheet]
            return
        person = self.interviewee(target)
        if person is not None:
            person.attribute_sheets = [a for a in person.attribute_sheets if a != attribute_sheet]
            return
        code = self.code(target)
        if code is not None:
            code.attribute_sheets = [a for a in code.attribute_sheets if a != attribute_sheet]

    def save_sheet(self, sheet: ResponseSheet) -> None:
        """Saves a response sheet; refused while blocking questions are
        unanswered. New options typed into open lists join the sheet."""
        ast = self.attribute_sheets.get(sheet.id.attribute_sheet)
        if ast is None:
            raise RuleError("That attribute sheet no longer exists.")
        completeness = SheetCompleteness.of(sheet.answers, ast)
        if not completeness.can_save:
            labels = ", ".join(q.label for q in completeness.missing_blocking)
            raise RuleError(f"Answer the mandatory questions first: {labels}.")
        s = sheet.clone()
        s.answers = {k: a for k, a in s.answers.items() if ast.question(k) is not None and not a.is_empty}
        s.updated = Stamp.now()
        self.responses[s.id] = s
        book = ast.clone()
        for q in book.questions:
            if q.type.uses_options and not q.strict:
                a = s.answers.get(q.key)
                for v in (a.values if a else []):
                    if v not in q.options:
                        q.options.append(v)
        if book != ast:
            self.attribute_sheets[ast.key] = book

    def delete_question(self, key: str, attribute_sheet: str) -> None:
        sheet = self.attribute_sheets.get(attribute_sheet)
        if sheet is not None:
            sheet.questions = [q for q in sheet.questions if q.key != key]
        self.drop_table_columns({key})
        for rid, r in self.responses.items():
            if rid.attribute_sheet == attribute_sheet:
                r.answers.pop(key, None)

    def drop_table_columns(self, questions: set) -> None:
        if not questions:
            return
        for t in list(self.settings.table_columns):
            kept = [q for q in self.settings.table_columns[t] if q not in questions]
            if kept:
                self.settings.table_columns[t] = kept
            else:
                del self.settings.table_columns[t]

    def answers(self, attribute_sheet: str, question: str, target: str) -> list:
        """Each researcher's answer (researcher key, Answer), empty answers
        left out, in the order of the researchers list ("" first)."""
        order: dict[str, int] = {}
        for i, r in enumerate(self.researchers):
            order.setdefault(r.key, i)
        found = []
        for sheet in self.responses.values():
            if sheet.id.attribute_sheet != attribute_sheet or sheet.id.target != target:
                continue
            a = sheet.answers.get(question)
            if a is None or a.is_empty:
                continue
            found.append((sheet.id.researcher, a))

        def rank(item):
            r = item[0]
            return (-1 if r == "" else order.get(r, 1 << 60), r)
        return sorted(found, key=rank)

    def attribute_sheets_for(self, target: str) -> list:
        if target in self.files:
            keys = self.files[target].attribute_sheets
        elif self.interviewee(target) is not None:
            keys = self.interviewee(target).attribute_sheets
        elif self.code(target) is not None:
            keys = self.code(target).attribute_sheets
        else:
            keys = []
        return [self.attribute_sheets[k] for k in keys if k in self.attribute_sheets]

    # People -----------------------------------------------------------------

    def delete_researcher(self, key: str) -> None:
        self.researchers = [r for r in self.researchers if r.key != key]
        for L in self.layers:
            if L.researcher == key:
                L.researcher = ""
        for m in self.speaker_maps.values():
            m.assignments = [a for a in m.assignments if a.person != key]

    def delete_interviewee(self, key: str) -> None:
        self.interviewees = [i for i in self.interviewees if i.key != key]
        for m in self.speaker_maps.values():
            m.assignments = [a for a in m.assignments if a.person != key]
        for rid in [r for r in self.responses if r.target == key]:
            del self.responses[rid]
        for L in self.layers:
            L.framework.pop(key, None)
