import asyncio
from utils.agent import InMemoryLogCallbackHandler

class AgentStatusLogger:
    """
    A utility to create user-friendly, step-by-step status messages
    that are streamed to the frontend.
    """
    def __init__(self, callback_handler: InMemoryLogCallbackHandler, total_steps: int = 5):
        self.handler = callback_handler
        self.step_count = 0
        self.total_steps = total_steps
        self.current_step_message = ""

    async def _log(self, message: str):
        """Internal log function to push messages through the handler."""
        await self.handler.log(message)

    async def start_step(self, message: str):
        """Logs the start of a new, numbered step."""
        self.step_count += 1
        self.current_step_message = message
        full_message = f"Step {self.step_count}/{self.total_steps}: {message}... 🤔"
        await self._log(full_message)

    async def update_step(self, message: str):
        """Updates the text of the current step without incrementing the count."""
        full_message = f"Step {self.step_count}/{self.total_steps}: {message}... 🤔"
        await self._log(full_message)

    async def add_detail(self, message: str, icon: str = "🔹"):
        """Adds a specific detail about the current step's progress."""
        await self._log(f"{icon} {message}")

    async def complete_step(self, message: str = "Done!"):
        """Logs the successful completion of the current step."""
        await self._log(f"✅ {message}")
    
    # --- ADD THIS METHOD ---
    async def fail_step(self, message: str = "Failed!"):
        """Logs the failure of the current step."""
        await self._log(f"❌ {message}")
    # -----------------------
    
    async def log_final_message(self, message: str = "All tasks complete. Generating final report."):
        """Logs the final message before the agent finishes its work."""
        await self._log(f"🎉 {message}")
