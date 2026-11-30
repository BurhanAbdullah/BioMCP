from __future__ import annotations

from pathlib import Path

import pytest

from biomcp_servers import sequence

FIXTURES = Path(__file__).parent / "fixtures" / "sequences"


def test_inspect_fasta_streams_records_and_hashes_source():
    result = sequence.inspect_fasta_file(str(FIXTURES / "example.fasta"))
    assert result["record_count"] == 2
    assert result["total_bases"] == 12
    assert result["min_sequence_length"] == 4
    assert result["max_sequence_length"] == 8
    assert result["sample_ids"] == ["seq1", "seq2"]
    assert len(result["sha256"]) == 64


def test_inspect_fastq_reports_phred_quality():
    result = sequence.inspect_fastq_file(str(FIXTURES / "example.fastq"))
    assert result["read_count"] == 2
    assert result["total_bases"] == 8
    assert result["mean_read_length"] == 4
    assert result["min_phred_quality"] == 39
    assert result["max_phred_quality"] == 40
    assert result["mean_phred_quality"] == 39.5


def test_inspect_gff_counts_features_and_contigs():
    result = sequence.inspect_gff_file(str(FIXTURES / "example.gff3"))
    assert result["feature_count"] == 3
    assert result["feature_types"] == {"CDS": 1, "exon": 1, "gene": 1}
    assert result["contigs"] == ["chr1", "chr2"]
    assert result["strand_counts"] == {"+": 2, "-": 1}


def test_inspect_vcf_counts_variants_and_samples():
    result = sequence.inspect_vcf_file(str(FIXTURES / "example.vcf"))
    assert result["variant_count"] == 2
    assert result["contigs"] == ["chr1"]
    assert result["sample_count"] == 1
    assert result["sample_names"] == ["sample1"]
    assert result["alternate_allele_types"] == {"snv": 3}


@pytest.mark.parametrize("inspector,filename", [
    (sequence.inspect_fasta_file, "example.fasta"),
    (sequence.inspect_fastq_file, "example.fastq"),
    (sequence.inspect_gff_file, "example.gff3"),
    (sequence.inspect_vcf_file, "example.vcf"),
])
def test_inspectors_enforce_record_limit(inspector, filename):
    with pytest.raises(ValueError, match="max_records"):
        inspector(str(FIXTURES / filename), max_records=1)


def test_fasta_rejects_empty_file(tmp_path):
    path = tmp_path / "empty.fasta"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="no sequence records"):
        sequence.inspect_fasta_file(str(path))


def test_gff_rejects_invalid_coordinates(tmp_path):
    path = tmp_path / "invalid.gff3"
    path.write_text("chr1\tsrc\tgene\t0\t10\t.\t+\t.\tID=x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid coordinates"):
        sequence.inspect_gff_file(str(path))


def test_vcf_requires_column_header(tmp_path):
    path = tmp_path / "invalid.vcf"
    path.write_text("##fileformat=VCFv4.2\nchr1\t10\t.\tA\tG\t.\tPASS\t.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="#CHROM"):
        sequence.inspect_vcf_file(str(path))


def test_sequence_input_rejects_symlinks(tmp_path):
    target = tmp_path / "target.fasta"
    target.write_text(">x\nACGT\n", encoding="utf-8")
    link = tmp_path / "link.fasta"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available on this platform")
    with pytest.raises(ValueError, match="symbolic link"):
        sequence.inspect_fasta_file(str(link))


def test_sequence_input_rejects_non_regular_files(tmp_path):
    with pytest.raises(ValueError, match="regular file"):
        sequence.inspect_fasta_file(str(tmp_path))


def test_sequence_status_reports_blastplus_discovery(monkeypatch):
    monkeypatch.setattr(sequence.shutil, "which", lambda _: None)
    result = sequence.sequence_status()
    assert result["biopython"]["available"] is True
    assert result["blast_plus"] == {
        "available": False,
        "blastn_path": None,
        "version": None,
        "search_tools_implemented": False,
    }
