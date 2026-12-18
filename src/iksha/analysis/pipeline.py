"""
Core analysis pipeline for IKSHA.

Coordinates project sources, parsers, dependency resolvers, the
dependency graph, and reachability analysis without putting
language-specific logic into the orchestration layer.
"""

from dataclasses import dataclass, field, replace

from iksha.analysis.dead_code import DeadCodeResult, analyze_dead_code
from iksha.analysis.dynamic_evidence import DynamicEvidence
from iksha.analysis.entry_points import EntryPointResolver
from iksha.analysis.reachability import ReachabilityAnalyzer
from iksha.analysis.reachability_result import ReachabilityResult
from iksha.analysis.selector_usage import (
    SelectorUsage,
    analyze_selector_usage,
)
from iksha.analysis.selector_usage_result import SelectorUsageResult
from iksha.analysis.usage_index import HtmlIndex
from iksha.config.loader import load_config
from iksha.config.model import Config
from iksha.dependency.registry import ResolverRegistry
from iksha.dependency.result import ResolutionResult
from iksha.domain.file import File
from iksha.domain.project import Project
from iksha.domain.reference import (
    FILE_DEPENDENCY_KINDS,
    Reference,
    ReferenceKind,
)
from iksha.domain.resolution import ResolutionStatus
from iksha.findings.engine import generate_findings
from iksha.findings.model import Finding
from iksha.graph.dependency import DependencyGraph
from iksha.parsing.css import CssParser
from iksha.parsing.html_document import HtmlDocument
from iksha.parsing.javascript import JavascriptParser
from iksha.parsing.registry import ParserRegistry
from iksha.parsing.result import Diagnostic, Observation
from iksha.parsing.string_tokens import (
    StringTokenIndex,
    inline_blocks,
    mask_outside_blocks,
)
from iksha.references.extractor import ReferenceExtractor
from iksha.source.loader import SourceLoader


@dataclass
class AnalysisResult:
    """Complete result produced by one pipeline execution."""

    graph: DependencyGraph = field(
        default_factory=DependencyGraph
    )

    unresolved: list[ResolutionResult] = field(
        default_factory=list
    )

    diagnostics: list[Diagnostic] = field(
        default_factory=list
    )

    observations: list[Observation] = field(
        default_factory=list
    )
    html_documents: dict[File, HtmlDocument] = field(
        default_factory=dict
    )

    incomplete_files: set[File] = field(
        default_factory=set
    )

    references: list[Reference] = field(
        default_factory=list
    )
    selector_usage: SelectorUsageResult = field(
        default_factory=SelectorUsageResult
    )
    dynamic_evidence: DynamicEvidence = field(
        default_factory=DynamicEvidence
    )
    string_tokens: StringTokenIndex = field(
        default_factory=StringTokenIndex
    )
    inline_selectors: dict[File, list[Observation]] = field(
        default_factory=dict
    )
    reachability: ReachabilityResult | None = None
    dead_code: DeadCodeResult = field(
        default_factory=DeadCodeResult
    )
    findings: list[Finding] = field(
        default_factory=list
    )

    config: Config | None = None


class AnalysisPipeline:
    """
    Orchestrates the IKSHA analysis process.

    Responsibilities:

    - iterate authoritative project files
    - load source documents
    - select parsers
    - parse source
    - resolve supported references
    - construct the dependency graph
    - resolve configured entry points
    - classify file reachability
    - preserve unresolved references and diagnostics

    The pipeline itself contains no language-specific parsing rules.
    """

    def __init__(
        self,
        project: Project,
        source_loader: SourceLoader,
        parser_registry: ParserRegistry,
        resolver_registry: ResolverRegistry,
        config: Config | None = None,
        config_diagnostics: list[Diagnostic] | None = None,
    ) -> None:
        self.project = project
        self.source_loader = source_loader
        self.parser_registry = parser_registry
        self.resolver_registry = resolver_registry
        if config is None:
            loaded = load_config(project.root)
            config = loaded.config

            if config_diagnostics is None:
                config_diagnostics = loaded.diagnostics

        self.config = config
        self.config_diagnostics = list(
            config_diagnostics or ()
        )

    def run(self) -> AnalysisResult:
        """Run a fresh analysis of the project."""

        result = AnalysisResult(
            config=self.config,
            diagnostics=list(self.config_diagnostics),
        )

        # Ensure every resolver uses the authoritative File objects
        # belonging to this Project.
        self.resolver_registry.index_files(
            list(self.project.files.values())
        )

        extractor = ReferenceExtractor(
            self.project,
            self.resolver_registry,
        )

        for file in self._project_files():
            parser = self.parser_registry.get(
                file.file_type
            )

            if parser is None:
                continue

            document = self.source_loader.load(file)

            if not document.success:
                result.incomplete_files.add(file)

                result.diagnostics.append(
                    Diagnostic(
                        message=(
                            document.error
                            or "Source document could not be loaded"
                        ),
                        severity="error",
                        source=file,
                    )
                )
                continue

            if document.truncated:
                result.incomplete_files.add(file)

                result.diagnostics.append(
                    Diagnostic(
                        message=(
                            "File exceeds maxFileSizeMB and was truncated"
                        ),
                        severity="warning",
                        source=file,
                    )
                )

            parse_result = parser.parse(
                file,
                document,
            )

            if file.file_type == "html":
                result.html_documents[file] = (
                    parser.parse_document(
                        file,
                        document,
                    )
                )

            elif file.file_type == "php":
                html_parser = self.parser_registry.get("html")

                if html_parser is not None:
                    html_result = html_parser.parse(
                        file,
                        document,
                    )

                    parse_result.observations.extend(
                        html_result.observations
                    )
                    parse_result.diagnostics.extend(
                        html_result.diagnostics
                    )

                    result.html_documents[file] = (
                        html_parser.parse_document(
                            file,
                            document,
                        )
                    )
            if file.file_type in {"html", "php"}:
                self._parse_inline_scripts(
                    file,
                    document,
                    parse_result,
                )
                self._parse_inline_styles(
                    file,
                    document,
                    parse_result,
                    result.inline_selectors,
                )

            self._index_string_tokens(
                file,
                document,
                result.string_tokens,
            )
            if not parse_result.success:
                result.incomplete_files.add(file)
            result.diagnostics.extend(
                parse_result.diagnostics
            )
            result.observations.extend(
                parse_result.observations
            )

            for observation in parse_result.observations:
                reference = extractor.extract(observation)

                if reference is None:
                    continue

                result.references.append(reference)

                if (
                    reference.resolved
                    and reference.target is not None
                ):
                    result.graph.add(
                        source=file,
                        target=reference.target,
                        observation=observation,
                    )
                    continue

                if (
                    reference.kind in FILE_DEPENDENCY_KINDS
                    and reference.status
                    is not ResolutionStatus.EXTERNAL
                ):
                    result.unresolved.append(
                        ResolutionResult(
                            observation=observation,
                            target=reference.target,
                        )
                    )
        result.dynamic_evidence = DynamicEvidence.from_observations(
            result.observations,
            result.references,
        )
        result.selector_usage = self._analyze_selector_usage(
            result.observations,
            result.html_documents,
            result.incomplete_files,
            result.dynamic_evidence,
            result.string_tokens,
            result.inline_selectors,
        )
        resolver = EntryPointResolver(self.project)
        entry_points = resolver.resolve(self.config.entry_points)
        entry_points_guessed = False

        if not entry_points:
            entry_points = resolver.guess()
            entry_points_guessed = bool(entry_points)

            if entry_points_guessed:
                names = ", ".join(
                    file.relative_path for file in entry_points
                )
                reason = (
                    "None of the configured entry points were found"
                    if self.config.entry_points
                    else "No entry points are configured"
                )

                result.diagnostics.append(
                    Diagnostic(
                        message=(
                            f"{reason}; guessed {names}. Files they do "
                            "not reach are reported UNKNOWN, not "
                            "UNREACHABLE. Set \"entryPoints\" in the "
                            "config to choose the real entry points."
                        ),
                        severity="warning",
                    )
                )

        result.reachability = ReachabilityAnalyzer(
            result.graph,
        ).analyze(
            entry_points=entry_points,
            files=list(self.project.files.values()),
            references=result.references,
            entry_points_guessed=entry_points_guessed,
        )

        result.dead_code = analyze_dead_code(
            self.project.files.values(),
            result.reachability,
            result.selector_usage,
            result.dynamic_evidence,
            result.incomplete_files,
        )

        result.findings = generate_findings(
            result.dead_code,
            result.selector_usage,
        )

        return result
    def _parse_inline_scripts(
        self,
        file: File,
        document,
        parse_result,
    ) -> None:
        """Parse inline <script> blocks of an HTML or PHP file as JS."""

        masked = mask_outside_blocks(document.text, "script")

        if masked is None:
            return

        script_document = replace(document, text=masked)
        script_result = JavascriptParser().parse(
            file,
            script_document,
        )

        parse_result.observations.extend(script_result.observations)
        parse_result.diagnostics.extend(script_result.diagnostics)
    def _parse_inline_styles(
        self,
        file: File,
        document,
        parse_result,
        inline_selectors: dict[File, list[Observation]],
    ) -> None:
        """Parse inline <style> blocks of an HTML or PHP file as CSS."""

        masked = mask_outside_blocks(document.text, "style")

        if masked is None:
            return

        style_document = replace(document, text=masked)
        style_result = CssParser().parse(file, style_document)

        # Parse diagnostics are dropped on purpose: PHP-templated CSS
        # produces noise, and inline CSS is best-effort evidence.
        for observation in style_result.observations:
            if observation.kind is ReferenceKind.DOM_SELECTOR:
                inline_selectors.setdefault(file, []).append(
                    observation
                )
            else:
                # @import resolves relative to the page.
                parse_result.observations.append(observation)
    @staticmethod
    def _index_string_tokens(
        file: File,
        document,
        index: StringTokenIndex,
    ) -> None:
        """Record class-like words from string literals."""

        locate = document.location_at

        if file.file_type == "php":
            index.add_text(file, document.text, "php", locate)
        elif file.file_type in {"js", "javascript", "mjs", "jsx"}:
            index.add_text(file, document.text, "js", locate)

        if file.file_type in {"html", "php"}:
            for content, offset in inline_blocks(
                document.text,
                "script",
            ):
                index.add_text(
                    file,
                    content,
                    "js",
                    locate,
                    base_offset=offset,
                )
    def _project_files(self):
        """Return project files in deterministic order."""

        return sorted(
            self.project.files.values(),
            key=lambda file: (
                file.relative_path.lower(),
                file.relative_path,
            ),
        )
    def _analyze_selector_usage(
        self,
        observations: list[Observation],
        html_documents: dict[File, HtmlDocument],
        incomplete_files: set[File],
        dynamic_evidence: DynamicEvidence,
        string_tokens: StringTokenIndex,
        inline_selectors: dict[File, list[Observation]]
    ) -> SelectorUsageResult:
        """Correlate CSS selector observations with usage evidence."""

        usage_observations = [
            observation
            for observation in observations
            if (
                observation.kind in {
                    ReferenceKind.CLASS,
                    ReferenceKind.ID,
                }
                or (
                    observation.kind is ReferenceKind.DOM_SELECTOR
                    and observation.source is not None
                    and observation.source.file_type != "css"
                )
            )
        ]
        html_index = HtmlIndex.from_documents(html_documents)
        result: dict[File, tuple[SelectorUsage, ...]] = {}

        for file in self._project_files():
            if file.file_type == "css":
                selectors = [
                    observation
                    for observation in observations
                    if (
                        observation.source is file
                        and observation.kind
                        is ReferenceKind.DOM_SELECTOR
                    )
                ]
            else:
                selectors = inline_selectors.get(file, [])

            if not selectors:
                continue

            result[file] = tuple(
                replace(
                    analyze_selector_usage(
                        selector.value,
                        usage_observations,
                        html_documents=html_documents,
                        incomplete_files=incomplete_files,
                        dynamic_evidence=dynamic_evidence,
                        string_tokens=string_tokens,
                        html_index=html_index,
                    ),
                    location=selector.location,
                )
                for selector in selectors
            )

        return SelectorUsageResult(
            by_file=result,
        )
