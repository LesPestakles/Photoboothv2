"""
Envoi de la photo finale par e-mail, en pièce jointe, via SMTP standard.
Fonctionne avec Gmail (mot de passe d'application requis), Outlook, ou
n'importe quel serveur SMTP fourni par l'organisateur de l'événement.

Sécurité de la connexion (les deux modes ne sont PAS interchangeables) :
- "starttls" : connexion en clair puis passage en TLS  -> port 587 (le plus courant)
- "ssl"      : connexion chiffrée dès le départ        -> port 465
- "none"     : aucun chiffrement (serveurs locaux uniquement)
- "auto"     : 465 -> ssl ; sinon starttls si « Utiliser TLS » est coché
Utiliser le mauvais mode donne l'erreur « Connection unexpectedly closed: timed out ».
"""
from __future__ import annotations

import html
import re
import smtplib
import socket
import ssl
from email.message import EmailMessage


class EmailError(Exception):
    pass


def resolve_security(port: int, use_tls: bool, security: str = "auto") -> str:
    if security in ("ssl", "starttls", "none"):
        return security
    if int(port) == 465:
        return "ssl"
    return "starttls" if use_tls else "none"


def _friendly_error(exc: Exception, host: str, port: int, mode: str) -> str:
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return ("Identifiant ou mot de passe refusé par le serveur. "
                "Avec Gmail, il faut un « mot de passe d'application » (et non le mot de passe du compte).")
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "Le serveur a refusé l'adresse du destinataire."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "Le serveur a refusé l'adresse de l'expéditeur (utilisateur SMTP)."
    if isinstance(exc, socket.gaierror):
        return f"Serveur « {host} » introuvable : vérifiez son nom et la connexion Internet."
    if isinstance(exc, ConnectionRefusedError):
        return f"Connexion refusée par {host}:{port} : vérifiez le port, le pare-feu ou l'antivirus."
    if isinstance(exc, ssl.SSLError):
        return (f"Erreur de chiffrement (mode {mode.upper()}, port {port}). "
                "Essayez l'autre mode : STARTTLS pour le port 587, SSL pour le port 465.")
    if isinstance(exc, (smtplib.SMTPServerDisconnected, TimeoutError, socket.timeout)):
        return (f"Le serveur {host} n'a pas répondu (mode {mode.upper()}, port {port}). "
                "Vérifiez que le mode correspond au port (587 → STARTTLS, 465 → SSL) "
                "et que la connexion Internet, le pare-feu ou l'antivirus ne bloquent pas ce port.")
    return f"Échec de l'envoi de l'e-mail : {exc}"


_URL_RE = re.compile(r"(https?://[^\s<]+)")


def _html_block(text: str) -> str:
    """Texte -> HTML sûr : caractères échappés, liens cliquables, retours à la ligne."""
    escaped = html.escape(text.strip())
    escaped = _URL_RE.sub(r'<a href="\1" style="color:inherit">\1</a>', escaped)
    return escaped.replace("\n", "<br>")


def build_bodies(body: str, footers: list[str] | None = None) -> tuple[str, str]:
    """(texte brut, HTML) du mail. Les `footers` (mentions légales, publicité…)
    s'affichent à la fin, en plus petit et en gris, sous un séparateur."""
    footers = [f for f in (footers or []) if f and f.strip()]

    plain = body.strip()
    if footers:
        plain += "\n\n-- \n" + "\n\n".join(f.strip() for f in footers)

    font = "font-family:Arial,Helvetica,sans-serif"
    page = f'<div style="{font};font-size:15px;color:#222;line-height:1.55">{_html_block(body)}</div>'
    if footers:
        page += '<hr style="border:none;border-top:1px solid #ddd;margin:28px 0 12px">'
        page += "".join(
            f'<p style="{font};font-size:11px;color:#888;line-height:1.45;margin:0 0 8px">{_html_block(f)}</p>'
            for f in footers
        )
    return plain, f"<!doctype html><html><body>{page}</body></html>"


def send_photo_by_email(
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    use_tls: bool,
    from_name: str,
    to_address: str,
    attachments: list[tuple[str, str]] | None = None,
    subject: str = "Votre photo souvenir !",
    body: str = "Merci d'avoir participé au photobooth, voici votre photo.",
    footers: list[str] | None = None,
    security: str = "auto",
    timeout: float = 15.0,
) -> None:
    """attachments : liste de (chemin du fichier, nom affiché dans le mail)."""
    if not smtp_host or not smtp_user:
        raise EmailError("Configuration SMTP incomplète (hôte / utilisateur manquant).")

    port = int(smtp_port)
    mode = resolve_security(port, use_tls, security)
    password = smtp_password
    if "gmail" in smtp_host.lower():
        password = password.replace(" ", "")      # les mots de passe d'application s'affichent avec des espaces

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{from_name} <{smtp_user}>"
    msg["To"] = to_address
    plain, html_body = build_bodies(body, footers)
    msg.set_content(plain)
    msg.add_alternative(html_body, subtype="html")
    for path, filename in attachments or []:
        with open(path, "rb") as f:
            msg.add_attachment(f.read(), maintype="image", subtype="jpeg", filename=filename)

    context = ssl.create_default_context()
    try:
        if mode == "ssl":
            server = smtplib.SMTP_SSL(smtp_host, port, timeout=timeout, context=context)
        else:
            server = smtplib.SMTP(smtp_host, port, timeout=timeout)
        with server:
            server.ehlo()
            if mode == "starttls":
                server.starttls(context=context)
                server.ehlo()
            server.login(smtp_user, password)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailError(_friendly_error(exc, smtp_host, port, mode)) from exc
