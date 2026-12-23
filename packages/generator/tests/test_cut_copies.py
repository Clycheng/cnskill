from cnskill_gen.models import Chunk
from cnskill_gen.validate.copyright import MAX_RUN_CHARS, cut_copies, longest_overlap, shingles_of

LONG = "We should not expect that the way we position the company to investors matches the way we sell. " * 4


def test_long_copy_is_cut_and_the_rest_stays():
    s = shingles_of([Chunk(id="S01-c001", source_id="S01", section="a", text=LONG)])
    out = cut_copies(f"案例：作者说“{LONG.strip()}”，所以要分开写。", s)
    assert longest_overlap(out, s) <= MAX_RUN_CHARS and out.startswith("案例：作者说“We should") and out.endswith("”，所以要分开写。")


def test_short_quote_and_own_words_are_untouched():
    s = shingles_of([Chunk(id="S01-c001", source_id="S01", section="a", text=LONG)])
    own = f"原句：{LONG[:90]}。" + "这是自己的话。" * 40
    assert cut_copies(own, s) == own
