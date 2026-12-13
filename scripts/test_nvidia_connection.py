import sys
import os

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from app.config import settings
from app.services.nvidia_client import NvidiaClient

console = Console()


def main():
    provider = settings.effective_llm_provider
    if provider == "huggingface":
        provider_title = "Hugging Face"
    else:
        provider_title = "Groq"

    console.print(
        Panel.fit(
            f"[bold cyan]{provider_title} Model Connectivity Check[/bold cyan]\n"
            f"Validating API credentials and inference endpoints ({settings.effective_llm_model})...",
            border_style="cyan",
        )
    )

    table = Table(show_header=True, header_style="bold magenta")
    table.add_column("Setting", style="dim")
    table.add_column("Current Value")

    table.add_row("Provider", provider.upper())
    table.add_row("Base URL", settings.effective_llm_base_url)
    table.add_row("Model", settings.effective_llm_model)

    raw_key = settings.effective_llm_api_key
    key_masked = (
        f"{raw_key[:8]}...{raw_key[-4:]}"
        if len(raw_key) > 12
        else ("[red]NOT SET[/red]" if not raw_key else "[yellow]Too short / Placeholder[/yellow]")
    )
    table.add_row("API Key / Token", key_masked)

    console.print(table)

    if not raw_key or "your_" in raw_key:
        if provider == "groq":
            console.print(
                "\n[bold yellow]⚠️ GROQ_API_KEY is not set or still set to placeholder in .env![/bold yellow]\n"
                "1. Visit [bold underline blue]https://console.groq.com/keys[/bold underline blue] to generate a free Groq API key.\n"
                "2. Paste it into [bold green].env[/bold green] as `GROQ_API_KEY=gsk_...`\n"
                "3. Model is configured as: `GROQ_MODEL=deepseek-r1-distill-qwen-32b`\n"
                "4. Run this script again: [bold cyan]python scripts/test_nvidia_connection.py[/bold cyan]\n"
            )
        elif provider == "huggingface":
            console.print(
                "\n[bold yellow]⚠️ HF_TOKEN is not set or still set to placeholder in .env![/bold yellow]\n"
                "1. Visit [bold underline blue]https://huggingface.co/settings/tokens[/bold underline blue] to generate a User Access Token.\n"
                "2. Paste it into [bold green].env[/bold green] as `HF_TOKEN=hf_...`\n"
                "3. Model is set to: `HF_MODEL=deepseek-ai/DeepSeek-R1-Distill-Qwen-32B`\n"
                "4. Run this script again: [bold cyan]python scripts/test_nvidia_connection.py[/bold cyan]\n"
            )
        else:
            console.print(
                "\n[bold yellow]⚠️ GROQ_API_KEY is not set or still set to placeholder in .env![/bold yellow]\n"
                "1. Visit [bold underline blue]https://console.groq.com/keys[/bold underline blue] to generate a free Groq API key.\n"
                "2. Paste it into [bold green].env[/bold green] as `GROQ_API_KEY=gsk_...`\n"
                "3. Run this script again: [bold cyan]python scripts/test_nvidia_connection.py[/bold cyan]\n"
            )
        return

    console.print(f"\n[dim]Sending test ping to [bold]{settings.effective_llm_model}[/bold] via {provider_title}...[/dim]")

    client = NvidiaClient()
    result = client.check_connection()

    if result.get("success"):
        console.print(
            Panel(
                f"[bold green]✅ Connection Successful![/bold green]\n\n"
                f"[bold]Provider:[/bold] {result.get('provider')}\n"
                f"[bold]Model:[/bold] {result.get('model')}\n"
                f"[bold]Response:[/bold] {result.get('response')}",
                border_style="green",
            )
        )
    else:
        console.print(
            Panel(
                f"[bold red]❌ Connection Failed[/bold red]\n\n"
                f"[bold]Provider:[/bold] {result.get('provider')}\n"
                f"[bold]Error:[/bold] {result.get('error')}\n\n"
                "Please verify your API key / token and check if the selected model endpoint is accessible.",
                border_style="red",
            )
        )



if __name__ == "__main__":
    main()
