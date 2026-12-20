"""Per-reply streaming checks. No conversation data is logged."""
import re
import unicodedata
from collections import deque

_BOUNDARY = re.compile(r'(?<=[.!?。！？])(?=\s|$|[\u3400-\u9fff])')
_WORD = re.compile(r"[\u3400-\u9fff]|[^\W_]+", re.UNICODE)


def words(text):
    return tuple(_WORD.findall(unicodedata.normalize("NFKC", text).casefold()))


def prompt_history(history):
    """Keep caller audio and only the newest copy of a long repeated answer."""
    seen = set()
    result = []
    for key, answer in reversed(history):
        signature = words(answer)
        if len(signature) >= 5 and signature in seen:
            answer = "(Same answer as later in this conversation.)"
        seen.add(signature)
        result.append((key, answer))
    return result[::-1]


# Similarity alone cannot distinguish antonyms or a reversal of roles.
# Permit only conservative wording changes and equivalent clause order.
_EQUIVALENTS = {"each": "every", "began": "started", "finished": "completed",
                "perhaps": "maybe", "rapidly": "quickly", "reached": "arrived"}
_FILLERS = {"a", "an", "the", "really", "basically", "essentially"}


def _meaning(tokens):
    core = tuple(_EQUIVALENTS.get(w, w) for i, w in enumerate(tokens)
                 if w not in _FILLERS and not (i and w == "at" and tokens[i-1] == "arrived"))
    for join in ("is", "are"):
        if core.count(join) == 1:
            i = core.index(join)
            # Require substantial clauses on both sides. Keep temporal
            # sequences and action sentences in their original order.
            if min(i, len(core)-i-1) >= 2:
                return join, sorted((core[:i], core[i+1:]))
    return core


class ReplyGuard:
    def __init__(self, embed=None):
        self.embed = embed
        self.deliberate = False
        self.sentences = deque(maxlen=8)
        self.fragment = ""
        self.stopped = False

    def near_duplicate(self, tokens):
        if self.embed is None or self.deliberate or len(tokens) < 8:
            return False
        # Cheap lexical screen first. Don't squash changing numbers, steps
        # or negations. Never embed an opening sentence with no candidates.
        meaning = _meaning(tokens)
        current = set(tokens)
        for old in reversed(self.sentences):
            if len(old) < 8 or tokens == old or meaning != _meaning(old):
                continue
            shared = current.intersection(old)
            if len(shared) < max(5, .65 * max(len(current), len(set(old)))):
                continue
            try:
                if float(self.embed(" ".join(tokens)) @ self.embed(" ".join(old))) >= .95:
                    return True
            except Exception:
                self.embed = None
                return False
        return False

    def accept(self, text):
        """Return the safe prefix, including when a packet contains several sentences."""
        prefix = self.fragment
        combined = (prefix + " " + text).strip()
        start = len(combined) - len(text)
        offset = 0
        for part in _BOUNDARY.split(combined):
            if not part:
                continue
            tokens = words(part)
            complete = part.endswith((".", "?", "!", "。", "？", "！"))
            if tokens and complete:
                recent = list(self.sentences)
                if ((not self.deliberate and len(tokens) >= 4 and recent and tokens == recent[-1])
                        or recent[-4:].count(tokens) >= 2
                        or (not prefix and self.near_duplicate(tokens))):
                    self.stopped = True
                    return combined[start:offset].strip()
                self.sentences.append(tokens)
            # Catch punctuation-free loops across arbitrary packet boundaries.
            # Allow two passes for emphasis, three for single words.
            matches = list(_WORD.finditer(part))
            for end in range(4, len(matches) + 1):
                for size in range(1, min(40, end // 3) + 1):
                    count = 4 if size == 1 else 3
                    if end < count * size:
                        continue
                    block = tokens[end-size:end]
                    if tokens[end-count*size:end] == block * count:
                        self.stopped = True
                        cut = offset + matches[end-size].start()
                        return combined[start:cut].strip()
            self.fragment = "" if complete else part.strip()
            offset += len(part)
        return text


def voice_budget(spoken_tokens):
    # About 21.5 codec frames per second. Give short phrases ample room for
    # pauses and pronunciation without budgeting for unspoken directions.
    return min(420, 80 + 24 * spoken_tokens)
