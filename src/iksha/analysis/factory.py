"""
Factories for constructing the IKSHA analysis engine.
"""

from iksha.analysis.pipeline import AnalysisPipeline
from iksha.config.loader import load_config
from iksha.config.model import Config
from iksha.dependency.defaults import register_default_resolvers
from iksha.domain.project import Project
from iksha.parsing.defaults import register_default_parsers
from iksha.parsing.registry import ParserRegistry
from iksha.parsing.result import Diagnostic
from iksha.source.loader import SourceLoader
from iksha.config.model import CaseSensitivity, Config

def create_analysis_pipeline(
    project: Project,
    *,
    config: Config | None = None,
    config_diagnostics: list[Diagnostic] | None = None,
    parser_registry: ParserRegistry | None = None,
    source_loader: SourceLoader | None = None,
) -> AnalysisPipeline:
    """
    Construct an analysis pipeline with the built-in components.

    When ``config`` is omitted it is loaded once from the project root
    and its load-time diagnostics are carried into the analysis result.
    Callers that already loaded a configuration can pass both the
    config and its diagnostics.

    Custom parser registries and source loaders can be supplied when
    callers need to override the default application configuration.
    """

    diagnostics = list(config_diagnostics or ())

    if config is None:
        loaded = load_config(project.root)
        config = loaded.config
        diagnostics = list(loaded.diagnostics)

    if parser_registry is None:
        parser_registry = register_default_parsers()

    if source_loader is None:
        source_loader = SourceLoader(
            max_file_size_mb=config.max_file_size_mb,
        )

    resolver_registry = register_default_resolvers(
        project,
        case_sensitive=(
            config.effective_case_sensitivity
            is not CaseSensitivity.INSENSITIVE
        ),
    )

    return AnalysisPipeline(
        project=project,
        source_loader=source_loader,
        parser_registry=parser_registry,
        resolver_registry=resolver_registry,
        config=config,
        config_diagnostics=diagnostics,
    )