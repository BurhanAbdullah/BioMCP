"""Sequence and annotation inspection tools for BioMCP."""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from bioio.core import sha256_file
from biomcp.http import create_streamable_http_app


def _checked_path(path: str) -> Path:
    """Validate a local sequence file before any parser opens it."""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("path must be a non-empty string")
    source = Path(path).expanduser()
    try:
        info = source.lstat()
    except FileNotFoundError:
        raise FileNotFoundError(f"Sequence file not found: {source}") from None
    if stat.S_ISLNK(info.st_mode):
        raise ValueError("Sequence input must not be a symbolic link")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Sequence input must be a regular file")
    limit = int(os.getenv("BIOMCP_MAX_SEQUENCE_FILE_BYTES", str(256 * 1024**2)))
    if limit <= 0:
        raise ValueError("BIOMCP_MAX_SEQUENCE_FILE_BYTES must be positive")
    if info.st_size > limit:
        raise ValueError("Sequence input exceeds BIOMCP_MAX_SEQUENCE_FILE_BYTES")
    return source.absolute()


def _max_records(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 1_000_000:
        raise ValueError("max_records must be an integer between 1 and 1000000")
    return value


def _sequence_io():
    try:
        from Bio import SeqIO
    except ImportError as exc:
        raise RuntimeError("Install sequence support with: pip install 'biomcp[sequence]'") from exc
    return SeqIO


def _source_identity(path: Path, file_format: str) -> dict[str, Any]:
    digest, size = sha256_file(path)
    return {
        "format": file_format,
        "size_bytes": size,
        "sha256": digest,
    }


def inspect_fasta_file(path: str, max_records: int = 100_000) -> dict[str, Any]:
    """Stream a FASTA file and summarize record identifiers and sequence lengths."""
    source = _checked_path(path)
    limit = _max_records(max_records)
    seq_io = _sequence_io()
    count = 0
    total_length = 0
    min_length: int | None = None
    max_length = 0
    sample_ids: list[str] = []
    symbols: set[str] = set()
    with source.open("r", encoding="utf-8") as handle:
        for record in seq_io.parse(handle, "fasta"):
            if count >= limit:
                raise ValueError(f"FASTA contains more than max_records={limit}")
            sequence = str(record.seq)
            if not record.id or not sequence:
                raise ValueError("FASTA records must have an identifier and non-empty sequence")
            length = len(sequence)
            count += 1
            total_length += length
            min_length = length if min_length is None else min(min_length, length)
            max_length = max(max_length, length)
            symbols.update(sequence.upper())
            if len(sample_ids) < 10:
                sample_ids.append(record.id)
    if count == 0:
        raise ValueError("FASTA file contains no sequence records")
    return {
        "path": str(source),
        **_source_identity(source, "fasta"),
        "record_count": count,
        "total_bases": total_length,
        "min_sequence_length": min_length,
        "max_sequence_length": max_length,
        "mean_sequence_length": total_length / count,
        "sequence_symbols": sorted(symbols),
        "sample_ids": sample_ids,
    }


def inspect_fastq_file(path: str, max_records: int = 100_000) -> dict[str, Any]:
    """Stream FASTQ reads and summarize read lengths and Phred quality scores."""
    source = _checked_path(path)
    limit = _max_records(max_records)
    seq_io = _sequence_io()
    count = 0
    total_length = 0
    min_length: int | None = None
    max_length = 0
    quality_count = 0
    quality_sum = 0
    min_quality: int | None = None
    max_quality = 0
    sample_ids: list[str] = []
    with source.open("r", encoding="utf-8") as handle:
        for record in seq_io.parse(handle, "fastq"):
            if count >= limit:
                raise ValueError(f"FASTQ contains more than max_records={limit}")
            sequence = str(record.seq)
            qualities = record.letter_annotations.get("phred_quality")
            if not record.id or not sequence or qualities is None or len(qualities) != len(sequence):
                raise ValueError("FASTQ records require an identifier, sequence, and per-base qualities")
            count += 1
            length = len(sequence)
            total_length += length
            min_length = length if min_length is None else min(min_length, length)
            max_length = max(max_length, length)
            if qualities:
                quality_count += len(qualities)
                quality_sum += sum(qualities)
                current_min = min(qualities)
                min_quality = current_min if min_quality is None else min(min_quality, current_min)
                max_quality = max(max_quality, max(qualities))
            if len(sample_ids) < 10:
                sample_ids.append(record.id)
    if count == 0:
        raise ValueError("FASTQ file contains no read records")
    return {
        "path": str(source),
        **_source_identity(source, "fastq"),
        "read_count": count,
        "total_bases": total_length,
        "min_read_length": min_length,
        "max_read_length": max_length,
        "mean_read_length": total_length / count,
        "mean_phred_quality": quality_sum / quality_count if quality_count else None,
        "min_phred_quality": min_quality,
        "max_phred_quality": max_quality if quality_count else None,
        "sample_ids": sample_ids,
    }


def inspect_gff_file(path: str, max_records: int = 1_000_000) -> dict[str, Any]:
    """Validate and summarize GFF3/GTF nine-column feature records."""
    source = _checked_path(path)
    limit = _max_records(max_records)
    feature_types: Counter[str] = Counter()
    contigs: set[str] = set()
    strands: Counter[str] = Counter()
    count = 0
    with source.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if line.startswith("##FASTA"):
                break
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != 9:
                raise ValueError(f"GFF/GTF line {line_number} must contain exactly 9 tab-separated columns")
            seqid, source_name, feature, start_text, end_text, score, strand, phase, attributes = fields
            if not seqid or not source_name or not feature:
                raise ValueError(f"GFF/GTF line {line_number} has an empty required column")
            try:
                start, end = int(start_text), int(end_text)
            except ValueError as exc:
                raise ValueError(f"GFF/GTF line {line_number} has non-integer coordinates") from exc
            if start < 1 or end < start:
                raise ValueError(f"GFF/GTF line {line_number} has invalid coordinates")
            if score != ".":
                try:
                    float(score)
                except ValueError as exc:
                    raise ValueError(f"GFF/GTF line {line_number} has an invalid score") from exc
            if strand not in {"+", "-", ".", "?"}:
                raise ValueError(f"GFF/GTF line {line_number} has an invalid strand")
            if phase not in {".", "0", "1", "2"}:
                raise ValueError(f"GFF/GTF line {line_number} has an invalid phase")
            count += 1
            if count > limit:
                raise ValueError(f"GFF/GTF contains more than max_records={limit}")
            feature_types[feature] += 1
            contigs.add(seqid)
            strands[strand] += 1
            if not attributes:
                raise ValueError(f"GFF/GTF line {line_number} has an empty attributes column")
    if count == 0:
        raise ValueError("GFF/GTF file contains no feature records")
    return {
        "path": str(source),
        **_source_identity(source, "gff-gtf"),
        "feature_count": count,
        "feature_types": dict(sorted(feature_types.items())),
        "contig_count": len(contigs),
        "contigs": sorted(contigs)[:100],
        "strand_counts": dict(sorted(strands.items())),
    }


def inspect_vcf_file(path: str, max_records: int = 1_000_000) -> dict[str, Any]:
    """Validate and summarize VCF records, including declared sample columns."""
    source = _checked_path(path)
    limit = _max_records(max_records)
    expected = ["#CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER", "INFO"]
    columns: list[str] | None = None
    contigs: set[str] = set()
    variant_types: Counter[str] = Counter()
    count = 0
    with source.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            if line.startswith("##"):
                continue
            if line.startswith("#CHROM"):
                columns = line.rstrip("\r\n").split("\t")
                if columns[:8] != expected or len(columns) < 8:
                    raise ValueError("VCF header must begin with the eight required VCF columns")
                if len(columns) > 8 and columns[8] != "FORMAT":
                    raise ValueError("VCF sample columns must be preceded by FORMAT")
                continue
            if line.startswith("#"):
                raise ValueError(f"VCF line {line_number} contains an unexpected header")
            if columns is None:
                raise ValueError("VCF data records appeared before the #CHROM header")
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != len(columns):
                raise ValueError(f"VCF line {line_number} does not match the #CHROM column count")
            chrom, pos_text, variant_id, ref, alt, qual, filter_value, info = fields[:8]
            if not chrom or not ref or not alt:
                raise ValueError(f"VCF line {line_number} has an empty chromosome, REF, or ALT")
            try:
                position = int(pos_text)
            except ValueError as exc:
                raise ValueError(f"VCF line {line_number} has a non-integer POS") from exc
            if position < 1:
                raise ValueError(f"VCF line {line_number} has an invalid POS")
            if qual != ".":
                try:
                    float(qual)
                except ValueError as exc:
                    raise ValueError(f"VCF line {line_number} has an invalid QUAL") from exc
            count += 1
            if count > limit:
                raise ValueError(f"VCF contains more than max_records={limit}")
            contigs.add(chrom)
            for allele in alt.split(","):
                if allele == ".":
                    variant_types["no_alternate"] += 1
                elif len(ref) == 1 and len(allele) == 1:
                    variant_types["snv"] += 1
                elif len(ref) < len(allele):
                    variant_types["insertion_or_complex"] += 1
                elif len(ref) > len(allele):
                    variant_types["deletion_or_complex"] += 1
                else:
                    variant_types["substitution_or_complex"] += 1
    if columns is None:
        raise ValueError("VCF file is missing the #CHROM header")
    if count == 0:
        raise ValueError("VCF file contains no variant records")
    return {
        "path": str(source),
        **_source_identity(source, "vcf"),
        "variant_count": count,
        "contig_count": len(contigs),
        "contigs": sorted(contigs)[:100],
        "alternate_allele_types": dict(sorted(variant_types.items())),
        "sample_count": max(0, len(columns) - 9),
        "sample_names": columns[9:],
    }


def sequence_status() -> dict[str, Any]:
    """Report Biopython and BLAST+ availability without running a search."""
    try:
        import Bio

        biopython = {"available": True, "version": str(Bio.__version__)}
    except ImportError:
        biopython = {"available": False, "version": None}
    blastn = shutil.which("blastn")
    blast_version = None
    if blastn:
        try:
            result = subprocess.run(
                [blastn, "-version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if result.returncode == 0:
                blast_version = (result.stdout or result.stderr).splitlines()[0][:200]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return {
        "biopython": biopython,
        "blast_plus": {
            "available": blastn is not None,
            "blastn_path": blastn,
            "version": blast_version,
            "search_tools_implemented": False,
        },
    }


def create_server() -> MCPServer:
    mcp = MCPServer("BioMCP-Sequence")

    @mcp.tool()
    def sequence_capabilities() -> dict[str, Any]:
        """Report sequence library and BLAST+ executable availability."""
        return sequence_status()

    @mcp.tool()
    def inspect_fasta(path: str, max_records: int = 100_000) -> dict[str, Any]:
        """Validate a FASTA file and summarize sequence records and lengths."""
        return inspect_fasta_file(path, max_records)

    @mcp.tool()
    def inspect_fastq(path: str, max_records: int = 100_000) -> dict[str, Any]:
        """Validate a FASTQ file and summarize read lengths and Phred quality."""
        return inspect_fastq_file(path, max_records)

    @mcp.tool()
    def inspect_gff(path: str, max_records: int = 1_000_000) -> dict[str, Any]:
        """Validate and summarize GFF3/GTF feature records."""
        return inspect_gff_file(path, max_records)

    @mcp.tool()
    def inspect_vcf(path: str, max_records: int = 1_000_000) -> dict[str, Any]:
        """Validate and summarize VCF variant records and sample columns."""
        return inspect_vcf_file(path, max_records)

    return mcp


def create_http_app() -> Any:
    """Create the hardened Streamable HTTP app for this server."""
    return create_streamable_http_app(create_server())


def main() -> None:
    create_server().run()


if __name__ == "__main__":
    main()
