import json
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.types import Command

from copilot.agent import build_agent
from copilot.cli import _final_reply, _run_agent, new_thread_id
from copilot.config import get_model
from copilot.logs import log_event, summarize_logs
from copilot.store import Store


DEFAULT_LOG_PATH = Path("logs/copilot.jsonl")


class QuickBasketUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("QuickBasket Copilot")
        self.root.geometry("1100x720")
        self.root.minsize(820, 560)
        self.root.configure(bg="#f4f6f8")

        self.thread_id = new_thread_id()
        self.store = Store()
        self.agent: Any = None
        self.busy = False

        self._configure_styles()
        self._build_layout()
        self._initialize_agent()

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Main.TFrame", background="#f4f6f8")
        style.configure("Sidebar.TFrame", background="#101828")
        style.configure("Card.TFrame", background="#ffffff")
        style.configure(
            "Header.TLabel",
            background="#101828",
            foreground="#ffffff",
            font=("Segoe UI", 14, "bold"),
        )
        style.configure(
            "Muted.TLabel",
            background="#101828",
            foreground="#98a2b3",
            font=("Segoe UI", 9),
        )
        style.configure(
            "Status.TLabel",
            background="#ffffff",
            foreground="#475467",
            font=("Segoe UI", 9),
        )

    def _build_layout(self) -> None:
        self.root.columnconfigure(0, weight=0)
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)

        sidebar = ttk.Frame(self.root, style="Sidebar.TFrame", width=260)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)

        brand = ttk.Frame(sidebar, style="Sidebar.TFrame")
        brand.pack(fill="x", padx=22, pady=(24, 18))
        ttk.Label(
            brand,
            text="QuickBasket",
            style="Header.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            brand,
            text="SUPPORT COPILOT",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        nav = ttk.Frame(sidebar, style="Sidebar.TFrame")
        nav.pack(fill="x", padx=14, pady=8)

        self.new_button = tk.Button(
            nav,
            text="+  New chat",
            command=self._new_chat,
            relief="flat",
            cursor="hand2",
            bg="#2e90fa",
            fg="white",
            activebackground="#1570ef",
            activeforeground="white",
            font=("Segoe UI", 10, "bold"),
            padx=12,
            pady=10,
        )
        self.new_button.pack(fill="x")

        quick_label = ttk.Label(
            sidebar,
            text="QUICK ACTIONS",
            style="Muted.TLabel",
        )
        quick_label.pack(anchor="w", padx=22, pady=(26, 8))

        for label, prompt in (
            ("Track an order", "Where is order "),
            ("Search products", "Find products for "),
            ("Check a refund", "Check a refund for "),
        ):
            button = tk.Button(
                sidebar,
                text=label,
                command=lambda value=prompt: self.message_entry.insert(
                    "end",
                    value,
                ),
                relief="flat",
                cursor="hand2",
                anchor="w",
                bg="#101828",
                fg="#eaecf0",
                activebackground="#1d2939",
                activeforeground="white",
                font=("Segoe UI", 10),
                padx=22,
                pady=7,
            )
            button.pack(fill="x")

        summary_frame = ttk.Frame(sidebar, style="Sidebar.TFrame")
        summary_frame.pack(side="bottom", fill="x", padx=18, pady=20)
        ttk.Label(
            summary_frame,
            text="SESSION",
            style="Muted.TLabel",
        ).pack(anchor="w")
        self.session_status = ttk.Label(
            summary_frame,
            text="Starting...",
            style="Header.TLabel",
        )
        self.session_status.pack(anchor="w", pady=(4, 10))
        self.log_summary = ttk.Label(
            summary_frame,
            text="",
            style="Muted.TLabel",
            justify="left",
        )
        self.log_summary.pack(anchor="w")

        main = ttk.Frame(self.root, style="Main.TFrame")
        main.grid(row=0, column=1, sticky="nsew")
        main.rowconfigure(1, weight=1)
        main.columnconfigure(0, weight=1)

        header = ttk.Frame(main, style="Card.TFrame")
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)

        title_frame = ttk.Frame(header, style="Card.TFrame")
        title_frame.grid(row=0, column=0, sticky="w", padx=24, pady=14)
        ttk.Label(
            title_frame,
            text="Staff support chat",
            background="#ffffff",
            foreground="#101828",
            font=("Segoe UI", 15, "bold"),
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            title_frame,
            text="Orders  •  Products  •  Refunds",
            style="Status.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        self.status_dot = tk.Canvas(
            header,
            width=12,
            height=12,
            bg="#ffffff",
            highlightthickness=0,
        )
        self.status_dot.grid(row=0, column=1, padx=(0, 6), pady=14)
        self.status_dot.create_oval(2, 2, 10, 10, fill="#12b76a", outline="")
        ttk.Label(
            header,
            text="Ready",
            style="Status.TLabel",
        ).grid(row=0, column=2, padx=(0, 24), pady=14)

        chat_card = ttk.Frame(main, style="Card.TFrame")
        chat_card.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 12))
        chat_card.rowconfigure(0, weight=1)
        chat_card.columnconfigure(0, weight=1)

        self.chat = tk.Text(
            chat_card,
            wrap="word",
            relief="flat",
            borderwidth=0,
            bg="#ffffff",
            fg="#344054",
            font=("Segoe UI", 11),
            padx=18,
            pady=16,
            state="disabled",
            cursor="arrow",
        )
        self.chat.grid(row=0, column=0, sticky="nsew")

        self.chat.tag_configure(
            "assistant",
            lmargin1=12,
            lmargin2=12,
            rmargin=180,
            spacing1=8,
            spacing3=8,
            background="#f2f4f7",
        )
        self.chat.tag_configure(
            "user",
            lmargin1=180,
            lmargin2=180,
            rmargin=12,
            spacing1=8,
            spacing3=8,
            background="#eaf4ff",
        )
        self.chat.tag_configure(
            "system",
            justify="center",
            foreground="#667085",
            font=("Segoe UI", 9),
            spacing1=8,
            spacing3=8,
        )

        composer = ttk.Frame(main, style="Main.TFrame")
        composer.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 18))
        composer.columnconfigure(0, weight=1)

        self.message_entry = tk.Entry(
            composer,
            relief="solid",
            borderwidth=1,
            font=("Segoe UI", 11),
            bg="#ffffff",
            fg="#101828",
            insertbackground="#101828",
        )
        self.message_entry.grid(row=0, column=0, sticky="ew", ipady=11)
        self.message_entry.bind("<Return>", lambda event: self._send_message())

        self.send_button = tk.Button(
            composer,
            text="Send",
            command=self._send_message,
            relief="flat",
            cursor="hand2",
            bg="#1570ef",
            fg="white",
            activebackground="#175cd3",
            activeforeground="white",
            font=("Segoe UI", 10, "bold"),
            padx=18,
        )
        self.send_button.grid(row=0, column=1, padx=(10, 0), ipady=7)

        self._append_system(
            "New conversation started. Ask about a QuickBasket order, product, or refund."
        )
        self._refresh_log_summary()

    def _initialize_agent(self) -> None:
        def initialize() -> None:
            try:
                model = get_model()
                agent = build_agent(
                    model=model,
                    store=self.store,
                    log_path=DEFAULT_LOG_PATH,
                )
                self.root.after(0, lambda: self._set_agent_ready(agent))
            except Exception as error:
                message = str(error)
                self.root.after(
                    0,
                    lambda: self._set_agent_error(message),
                )

        threading.Thread(target=initialize, daemon=True).start()

    def _set_agent_ready(self, agent: Any) -> None:
        self.agent = agent
        self.session_status.configure(text="Connected")
        self.status_dot.itemconfigure(self.status_dot.find_all()[0], fill="#12b76a")
        self._set_busy(False)

    def _set_agent_error(self, message: str) -> None:
        self.agent = None
        self.session_status.configure(text="Configuration needed")
        self.status_dot.itemconfigure(self.status_dot.find_all()[0], fill="#f04438")
        self._append_system(f"Could not start the copilot: {message}")
        self._set_busy(False)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.send_button.configure(
            state="disabled" if busy else "normal",
            text="Working..." if busy else "Send",
        )

    def _append_message(self, sender: str, text: str) -> None:
        self.chat.configure(state="normal")
        prefix = "You" if sender == "user" else "Copilot"
        tag = "user" if sender == "user" else "assistant"
        self.chat.insert("end", f"{prefix}\n{text}\n\n", tag)
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _append_system(self, text: str) -> None:
        self.chat.configure(state="normal")
        self.chat.insert("end", f"{text}\n", "system")
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _new_chat(self) -> None:
        self.thread_id = new_thread_id()
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self._append_system("New conversation started. Previous chat context cleared.")
        self._refresh_log_summary()

    def _refresh_log_summary(self) -> None:
        summary = summarize_logs(DEFAULT_LOG_PATH)
        self.log_summary.configure(
            text=(
                f"Messages  {summary['messages_in']} in / "
                f"{summary['messages_out']} out\n"
                f"Blocked  {summary['blocked']}\n"
                f"Refunds  {summary['refunds_approved']} approved"
            )
        )

    def _send_message(self) -> None:
        if self.busy:
            return
        text = self.message_entry.get().strip()
        if not text:
            return
        if self.agent is None:
            messagebox.showwarning(
                "Copilot unavailable",
                "Configure GOOGLE_API_KEY and MODEL before starting a chat.",
            )
            return

        command = text.casefold()
        if command == "exit":
            self.root.destroy()
            return

        self.message_entry.delete(0, "end")
        self._append_message("user", text)
        self._set_busy(True)
        threading.Thread(
            target=self._process_message,
            args=(text,),
            daemon=True,
        ).start()

    def _process_message(self, text: str) -> None:
        config = {"configurable": {"thread_id": self.thread_id}}
        seen_ids: set[str] = set()

        try:
            state, interrupts = _run_agent(
                self.agent,
                {"messages": [{"role": "user", "content": text}]},
                config,
                lambda message: self.root.after(
                    0,
                    lambda: self._append_system(message),
                ),
                seen_ids,
            )

            while interrupts:
                decisions = self._ask_staff_decisions(interrupts)
                state, interrupts = _run_agent(
                    self.agent,
                    Command(resume={"decisions": decisions}),
                    config,
                    lambda message: self.root.after(
                        0,
                        lambda: self._append_system(message),
                    ),
                    seen_ids,
                )

            reply = _final_reply(state)
            self.root.after(
                0,
                lambda message=reply: self._finish_reply(message),
            )
        except Exception as error:
            log_event(
                DEFAULT_LOG_PATH,
                "error",
                thread_id=self.thread_id,
                where="ui",
                error=type(error).__name__,
            )
            fallback_reply = (
                "I couldn't get a response from the model. "
                "Please check the connection and try again."
            )
            self.root.after(
                0,
                lambda message=fallback_reply: self._finish_reply(message),
            )

    def _ask_staff_decisions(self, interrupts: list[Any]) -> list[dict[str, str]]:
        decisions: list[dict[str, str]] = []
        for interrupt in interrupts:
            value = getattr(interrupt, "value", {})
            requests = value.get("action_requests", []) if isinstance(value, dict) else []
            for request in requests:
                if not isinstance(request, dict):
                    continue
                tool_name = str(request.get("name", ""))
                arguments = request.get("args", {})
                result = self._approval_dialog(tool_name, arguments)
                if result is not None:
                    decision, reason = result
                    log_event(
                        DEFAULT_LOG_PATH,
                        "approval",
                        thread_id=self.thread_id,
                        tool=tool_name,
                        decision=decision,
                        reason=reason,
                    )
                    decisions.append(
                        {
                            "type": decision,
                            "message": reason,
                        }
                        if decision == "reject"
                        else {"type": decision},
                    )
        return decisions

    def _approval_dialog(
        self,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> tuple[str, str] | None:
        completed: dict[str, tuple[str, str] | None] = {"result": None}
        completed_event = threading.Event()

        def ask() -> None:
            dialog = tk.Toplevel(self.root)
            dialog.title("Refund approval required")
            dialog.geometry("520x360")
            dialog.transient(self.root)
            dialog.grab_set()
            dialog.configure(bg="#ffffff")
            dialog.resizable(False, False)

            ttk.Style(dialog).configure(
                "Approval.TFrame",
                background="#ffffff",
            )
            frame = ttk.Frame(dialog, style="Approval.TFrame")
            frame.pack(fill="both", expand=True, padx=24, pady=20)

            tk.Label(
                frame,
                text="Staff approval required",
                bg="#ffffff",
                fg="#101828",
                font=("Segoe UI", 15, "bold"),
            ).pack(anchor="w")
            tk.Label(
                frame,
                text=f"Tool: {tool_name}",
                bg="#ffffff",
                fg="#475467",
                font=("Segoe UI", 10),
            ).pack(anchor="w", pady=(8, 10))

            details = tk.Text(
                frame,
                height=8,
                relief="flat",
                bg="#f2f4f7",
                fg="#344054",
                font=("Segoe UI", 10),
                padx=12,
                pady=10,
            )
            details.pack(fill="x")
            details.insert("1.0", json.dumps(arguments, indent=2, ensure_ascii=False))
            details.configure(state="disabled")

            tk.Label(
                frame,
                text="Reason",
                bg="#ffffff",
                fg="#344054",
                font=("Segoe UI", 10, "bold"),
            ).pack(anchor="w", pady=(12, 4))
            reason_entry = tk.Entry(
                frame,
                font=("Segoe UI", 10),
                relief="solid",
                borderwidth=1,
            )
            reason_entry.pack(fill="x", ipady=7)

            buttons = ttk.Frame(frame, style="Approval.TFrame")
            buttons.pack(fill="x", pady=(16, 0))

            def submit(decision: str) -> None:
                reason = reason_entry.get().strip()
                if not reason:
                    messagebox.showwarning(
                        "Reason required",
                        "Enter a reason for your approval or rejection.",
                        parent=dialog,
                    )
                    return
                completed["result"] = (decision, reason)
                completed_event.set()
                dialog.destroy()

            tk.Button(
                buttons,
                text="Reject",
                command=lambda: submit("reject"),
                relief="flat",
                bg="#fef3f2",
                fg="#b42318",
                activebackground="#fee4e2",
                font=("Segoe UI", 10, "bold"),
                padx=14,
                pady=8,
            ).pack(side="left")
            tk.Button(
                buttons,
                text="Approve",
                command=lambda: submit("approve"),
                relief="flat",
                bg="#12b76a",
                fg="white",
                activebackground="#079455",
                font=("Segoe UI", 10, "bold"),
                padx=14,
                pady=8,
            ).pack(side="right")

            dialog.protocol(
                "WM_DELETE_WINDOW",
                lambda: submit("reject"),
            )

        self.root.after(0, ask)
        completed_event.wait()
        return completed["result"]

    def _finish_reply(self, reply: str) -> None:
        self._set_busy(False)
        if not reply:
            reply = "I couldn't generate a reply. Please try again."
        self._append_message("assistant", reply)
        self._refresh_log_summary()


def main() -> None:
    root = tk.Tk()
    QuickBasketUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
