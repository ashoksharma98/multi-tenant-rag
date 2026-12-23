class RecursiveCharacterChunker:
    """
    Splits text into chunks of at most `chunk_size` CHARACTERS (not tokens: in
    the eval corpus, 500 characters came to at most 119 tokens), at the largest
    natural boundary that fits, with some overlap to preserve context.
    """

    def __init__(
        self, chunk_size: int = 500, chunk_overlap: int = 100, separators: list[str] | None = None
    ):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.separators = separators or ["\n\n", "\n", ". ", "? ", "! ", " ", ""]

    def split_text(self, text: str) -> list[str]:
        text = text.strip()
        if not text:
            return []

        return self._recursive_split(text, self.separators)

    def _recursive_split(self, text: str, separators: list[str]) -> list[str]:
        final_chunks: list[str] = []

        separator = separators[-1]
        new_separators = []

        for i, _s in enumerate(separators):
            if _s == "":
                separator = _s
                break
            if _s in text:
                separator = _s
                new_separators = separators[i + 1 :]
                break

        if separator != "":
            splits = text.split(separator)
        else:
            splits = list(text)

        good_splits: list[str] = []

        for s in splits:
            if len(s) <= self.chunk_size:
                good_splits.append(s)
            else:
                if good_splits:
                    merged = self._merge_splits(good_splits, separator)
                    final_chunks.extend(merged)
                    good_splits = []
                if new_separators:
                    other_info = self._recursive_split(s, new_separators)
                    final_chunks.extend(other_info)
                else:
                    final_chunks.append(s)

        if good_splits:
            merged = self._merge_splits(good_splits, separator)
            final_chunks.extend(merged)

        return final_chunks

    def _merge_splits(self, splits: list[str], separator: str) -> list[str]:
        chunks: list[str] = []
        current_doc: list[str] = []
        total = 0

        for s in splits:
            len_s = len(s)
            if total + len_s + (len(separator) if current_doc else 0) > self.chunk_size:
                if total > 0:
                    doc = separator.join(current_doc).strip()
                    if doc:
                        chunks.append(doc)

                    while total > self.chunk_overlap or (
                        total + len_s + len(separator) > self.chunk_size and total > 0
                    ):
                        popped = current_doc.pop(0)
                        total -= len(popped) + (len(separator) if current_doc else 0)

            current_doc.append(s)
            total += len_s + (len(separator) if len(current_doc) > 1 else 0)

        doc = separator.join(current_doc).strip()
        if doc:
            chunks.append(doc)

        return chunks
