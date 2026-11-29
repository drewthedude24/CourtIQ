import { useState, type FormEvent } from "react";

type Props = {
  // Called with the account's email once the server has set the login cookie.
  onLoggedIn: (email: string) => void;
};

// The email field and the Log in button. A new email makes a new account.
export function LoginForm({ onLoggedIn }: Props) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: form.get("email") }),
      });
      const answer = await response.json();
      if (response.ok) onLoggedIn(answer.email);
      else setError(answer.detail); // The server's sentence, like "Enter a real email address."
    } catch {
      setError("Couldn't reach the server. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="login" onSubmit={submit}>
      <label>
        Email
        <input name="email" type="email" autoComplete="email" required />
      </label>
      {error && <p className="login-error" role="alert">{error}</p>}
      <button className={busy ? "button disabled" : "button"} type="submit" disabled={busy}>
        Log in
      </button>
    </form>
  );
}
