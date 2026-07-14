from pathlib import Path

p = Path("cgmlst/alleles.py")
text = p.read_text(encoding="utf-8")

# Fix _register_canonical: use _CANONICAL_RC instead of _CANONICAL for RC
text = text.replace(
    "    rc_sha = hashlib.sha256(_reverse_complement(seq).encode(\"ascii\")).hexdigest()\n"
    "    _CANONICAL[(locus, rc_sha)] = aid\n",
    "    rc_sha = hashlib.sha256(_reverse_complement(seq).encode(\"ascii\")).hexdigest()\n"
    "    _CANONICAL_RC[(locus, rc_sha)] = aid\n",
)

# Fix _register_overlay: use _OVERLAY_RC instead of _OVERLAY for RC
text = text.replace(
    "    rc_sha = hashlib.sha256(_reverse_complement(seq).encode(\"ascii\")).hexdigest()\n"
    "    _OVERLAY[(locus, rc_sha)] = aid\n",
    "    rc_sha = hashlib.sha256(_reverse_complement(seq).encode(\"ascii\")).hexdigest()\n"
    "    _OVERLAY_RC[(locus, rc_sha)] = aid\n",
)

# Fix get_global_allele_id: also check RC dicts
old_lookup = """    locus_key = str(locus)
    sha_key = str(seq_sha256)
    for store in (_CANONICAL, _OVERLAY):
        if (locus_key, sha_key) in store:
            return store[(locus_key, sha_key)]"""
new_lookup = """    locus_key = str(locus)
    sha_key = str(seq_sha256)
    for store in (_CANONICAL, _CANONICAL_RC, _OVERLAY, _OVERLAY_RC):
        if (locus_key, sha_key) in store:
            return store[(locus_key, sha_key)]"""
text = text.replace(old_lookup, new_lookup, 1)

# Fix the both-orient sequence lookup section too
old_seq = """    if sequence:
        # both orients: compute sha for the provided seq as-is and for its rc; match either
        seq_sha = hashlib.sha256(sequence.encode("ascii")).hexdigest()
        rc_sha = hashlib.sha256(_reverse_complement(sequence).encode("ascii")).hexdigest()
        for cand in (seq_sha, rc_sha):
            for store in (_CANONICAL, _OVERLAY):
                if (locus_key, cand) in store:
                    return store[(locus_key, cand)]"""
new_seq = """    if sequence:
        seq_sha = hashlib.sha256(sequence.encode("ascii")).hexdigest()
        rc_sha = hashlib.sha256(_reverse_complement(sequence).encode("ascii")).hexdigest()
        for cand in (seq_sha, rc_sha):
            for store in (_CANONICAL, _CANONICAL_RC, _OVERLAY, _OVERLAY_RC):
                if (locus_key, cand) in store:
                    return store[(locus_key, cand)]"""
text = text.replace(old_seq, new_seq, 1)

p.write_text(text, encoding="utf-8")
print("Fixed RC dict usage in register + lookup")


