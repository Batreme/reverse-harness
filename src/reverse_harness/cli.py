import sys
from pathlib import Path
from typing import Optional
import typer
from rich.console import Console

from reverse_harness.config import (
    DEFAULT_STORAGE_DIR,
    DEFAULT_RAW_DIR,
    DEFAULT_SESSIONS_DIR,
    DEFAULT_FLEET_WIKI_DIR,
    DEFAULT_DB_PATH,
    UPSTREAM_DIR,
)
from reverse_harness.auth import login_interactive, list_profiles
from reverse_harness.capture import capture_web
from reverse_harness.analyze import analyze_target
from reverse_harness.storage import get_db, index_wiki_targets, search_patterns, render_search_results
from reverse_harness.route import route_task

app = typer.Typer(
    name="reverse-harness",
    help="Autonomous reverse-engineering harness: web capture, de-obfuscation, SQLite+Vector pattern index, and Obsidian dossier sync.",
    add_completion=False,
)

auth_app = typer.Typer(help="Manage authenticated browser sessions.")
app.add_typer(auth_app, name="auth")

console = Console()

@app.command()
def init():
    """Initializes harness storage directories, SQLite database, and checks submodules."""
    console.print("[bold cyan]Initializing reverse-harness environment...[/bold cyan]")
    
    DEFAULT_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_RAW_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

    # Initialize SQLite + sqlite-vec
    conn = get_db(DEFAULT_DB_PATH)
    conn.close()
    console.print(f"[bold green]✓ Database initialized at:[/bold green] {DEFAULT_DB_PATH}")

    # Check upstream reverse-skill submodule
    if UPSTREAM_DIR.exists() and (UPSTREAM_DIR / "skills").exists():
        console.print(f"[bold green]✓ Upstream reverse-skill detected at:[/bold green] {UPSTREAM_DIR}")
    else:
        console.print(f"[yellow]⚠️ Upstream reverse-skill submodule not initialized. Run:[/yellow] git submodule update --init --recursive")

    console.print("[bold green]✓ reverse-harness is ready to use![/bold green]")

@auth_app.command("login")
def auth_login(
    profile: str = typer.Argument(..., help="Name of the session profile to save (e.g. 'linear', 'twitter')"),
    url: str = typer.Option(..., "--url", "-u", help="URL to navigate to for authentication"),
):
    """Launches an interactive browser to log in and save session cookies/storage."""
    login_interactive(profile_name=profile, url=url)

@auth_app.command("list")
def auth_list():
    """Lists saved authenticated session profiles."""
    profiles = list_profiles()
    if not profiles:
        console.print("[yellow]No authenticated session profiles found in .sessions/[/yellow]")
        return
    console.print("[bold cyan]Saved Session Profiles:[/bold cyan]")
    for p in profiles:
        console.print(f"  • [green]{p}[/green]")

@app.command()
def capture(
    url: str = typer.Argument(..., help="Target website or application URL"),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Target name (defaults to sanitized domain)"),
    auth: Optional[str] = typer.Option(None, "--auth", "-a", help="Authentication profile name to apply"),
    wait: int = typer.Option(5, "--wait", "-w", help="Extra seconds to wait for async scripts/websockets"),
):
    """Performs headless capture of HAR network traffic, bundles, DOM, and client storage."""
    capture_web(url=url, target_name=name, auth_profile=auth, wait_seconds=wait)

@app.command()
def analyze(
    target: str = typer.Argument(..., help="Target name to analyze (must exist in raw/)"),
    wiki_dir: Optional[Path] = typer.Option(None, "--wiki-dir", help="Path to Fleet wiki targets directory"),
):
    """Parses raw capture data and generates the 5-document Obsidian dossier."""
    out_dir = analyze_target(target_name=target, wiki_dir=wiki_dir)
    console.print(f"[bold green]✓ Target '{target}' analyzed. Next, run 'reverse-harness index' to sync vectors.[/bold green]")

@app.command()
def index(
    wiki_dir: Optional[Path] = typer.Option(None, "--wiki-dir", help="Path to Fleet wiki targets directory"),
):
    """Scans all Obsidian target dossiers, extracts chunks, and syncs the SQLite+Vector index."""
    index_wiki_targets(wiki_dir=wiki_dir)

@app.command()
def query(
    search_term: str = typer.Argument(..., help="Natural language search term (e.g. 'optimistic updates', 'auth tokens')"),
    limit: int = typer.Option(5, "--limit", "-l", help="Maximum results to return"),
):
    """Semantically queries the reverse-engineered knowledge base for production patterns."""
    results = search_patterns(query_str=search_term, limit=limit)
    render_search_results(results, query=search_term)

@app.command()
def route(
    task: str = typer.Argument(..., help="Description of reverse engineering task, file, or challenge"),
):
    """Routes an arbitrary reverse engineering task using upstream reverse-skill playbooks."""
    route_task(task)

@app.command()
def batch(
    file_path: Optional[Path] = typer.Option(None, "--file", "-f", help="Text file containing one URL per line"),
    wait: int = typer.Option(3, "--wait", "-w", help="Wait seconds per site"),
    wiki_dir: Optional[Path] = typer.Option(None, "--wiki-dir", help="Path to Fleet wiki targets directory"),
):
    """Batch captures and analyzes multiple URLs from a file or interactive list, then indexes all."""
    if not file_path or not file_path.exists():
        console.print(f"[red]Error: URLs file not found at {file_path}[/red]")
        raise typer.Exit(code=1)

    lines = [line.strip() for line in file_path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.strip().startswith("#")]
    console.print(f"[bold cyan]Found {len(lines)} targets to reverse engineer in batch.[/bold cyan]\n")

    successful = []
    failed = []

    for idx, target_url in enumerate(lines, start=1):
        console.rule(f"[bold yellow]Target {idx}/{len(lines)}: {target_url}[/bold yellow]")
        try:
            target_dir = capture_web(url=target_url, wait_seconds=wait)
            target_name = target_dir.name
            analyze_target(target_name=target_name, wiki_dir=wiki_dir)
            successful.append((target_name, target_url))
        except Exception as e:
            console.print(f"[bold red]Failed on {target_url}:[/bold red] {e}")
            failed.append((target_url, str(e)))

    console.rule("[bold cyan]Batch Indexing[/bold cyan]")
    index_wiki_targets(wiki_dir=wiki_dir)

    console.print(f"\n[bold green]✓ Batch Complete![/bold green] Successfully analyzed: {len(successful)} | Failed: {len(failed)}")
    for name, u in successful:
        console.print(f"  • [green]✓[/green] [bold]{name}[/bold] ({u})")
    for u, err in failed:
        console.print(f"  • [red]✗[/red] {u} ({err})")

@app.command()
def dna():
    """Lists extracted design archetypes, color ramps, and typography rules."""
    from reverse_harness.dna import list_archetypes
    list_archetypes()


@app.command("index-prompts")
def index_prompts(
    wiki_dir: Optional[Path] = typer.Option(None, "--wiki-dir", help="Path to Fleet wiki targets directory"),
    raw_dir: Optional[Path] = typer.Option(None, "--raw-dir", help="Path to reverse-harness raw/ directory"),
):
    """Builds the hybrid SQLite + sqlite-vec prompt-composer index from all live behavioral_journey_v2 targets."""
    from reverse_harness.prompt_composer import index_behavioral_profiles

    w_dir = wiki_dir or DEFAULT_FLEET_WIKI_DIR
    r_dir = raw_dir or DEFAULT_RAW_DIR
    console.print(f"[bold cyan]Indexing live behavioral_journey_v2 targets from:[/bold cyan] [green]{w_dir}[/green]")
    stats = index_behavioral_profiles(wiki_targets_dir=w_dir, raw_dir=r_dir)
    console.print(
        f"[bold green]✓ Prompt composer index ready![/bold green] "
        f"Indexed: [bold]{stats['indexed']}[/bold] live targets "
        f"(light={stats['light']}, dark={stats['dark']}, low_signal={stats.get('low_signal_flagged', 0)}, general_only={stats.get('general_only', 0)}) | "
        f"Skipped blocked: {stats['skipped_blocked']}"
    )


@app.command("compose")
def compose(
    brief: str = typer.Argument(..., help="Natural-language app/UI brief (e.g. 'cool, modern, light, motion hero app for my design studio')"),
    stack: Optional[str] = typer.Option(None, "--stack", "-s", help="Optional target frontend stack (default: stack-agnostic)"),
    motion_engine: Optional[str] = typer.Option(
        None,
        "--motion-engine",
        "-m",
        help="Optional motion engine override: framer-motion | framer-lenis | r3f-framer | gsap-lenis | css-scroll | css-minimal",
    ),
    top_k: int = typer.Option(4, "--top-k", "-k", min=1, help="Number of verified live reference targets to retrieve"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Optional path to write the composed Markdown prompt"),
    as_json: bool = typer.Option(False, "--json", help="Output structured JSON instead of Markdown"),
):
    """Synthesizes a grounded, zero-AI-slop Master Generation Prompt from the verified live behavioral catalog."""
    import json as _json
    import sqlite3 as _sqlite3
    from reverse_harness.prompt_composer import compose_master_prompt

    try:
        res = compose_master_prompt(brief=brief, stack=stack, top_k=top_k, motion_engine=motion_engine)
    except (FileNotFoundError, ValueError, RuntimeError, _sqlite3.Error) as exc:
        Console(stderr=True).print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)
    val = res["validation"]
    intent = res["intent"]
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(_json.dumps(res, indent=2) if as_json else res["markdown"], encoding="utf-8")
        console.print(
            f"[bold green]✓ Wrote composed prompt to:[/bold green] {out} "
            f"(lines={val['line_count']}, refs={val['reference_count']}, "
            f"motion={intent.get('motion_tier')}/{intent.get('motion_engine')}, "
            f"layout={intent.get('layout_archetype')}, valid={val['ok']})"
        )
    elif as_json:
        print(_json.dumps(res, indent=2))
    else:
        print(res["markdown"])
    if not val["ok"]:
        Console(stderr=True).print(f"[bold red]Validation issues:[/bold red] {val['issues']}")
        raise typer.Exit(code=1)

@app.command()
def scaffold(
    name: str = typer.Argument(..., help="New application repository name (e.g. 'aura-studio')"),
    concept: str = typer.Option(..., "--concept", "-c", help="Application concept or headline"),
    style: str = typer.Option("dark-luxury", "--style", "-s", help="Design archetype (dark-luxury, minimal-editorial, cinematic-studio, modern-boutique)"),
    install: bool = typer.Option(False, "--install", "-i", help="Run npm install automatically"),
):
    """Scaffolds a new Next.js 15 application based on reverse-engineered design DNA."""
    from reverse_harness.scaffold import scaffold_nextjs_app
    import subprocess
    
    out_dir = scaffold_nextjs_app(project_name=name, concept=concept, archetype_key=style)
    
    if install:
        console.print("[dim]Installing npm dependencies...[/dim]")
        subprocess.run(["npm", "install"], cwd=str(out_dir))
        console.print("[bold green]✓ Dependencies installed![/bold green]")
    
    console.print(f"\n[bold green]🚀 Next Steps to run your new app:[/bold green]")
    console.print(f"  cd {out_dir}")
    if not install:
        console.print(f"  npm install")
    console.print(f"  npm run dev\n")

def main():
    app()

if __name__ == "__main__":
    main()
