"""Préparer les comptes et les dossiers budgétaires hors ligne, sans serveur."""
import argparse
from contextlib import contextmanager
import getpass
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import warnings

from sqlalchemy import create_engine, insert, select

from . import access_matrix, collaboration as c, mfa, read_access, workflow_builder, write_access
from .commissioning import coverage
from .pilot_transfer import exact_schema
from .private_host import private_path
from .production_check import account_checks
from .restore_copy import verify

# This marker lives in the SQLite header. The PostgreSQL schema stays unchanged.
APPLICATION_ID = 0x44465631
ROLES = {
    "Préparation": ("editor", ["create", "edit", "submit"]),
    "Contrôle": ("reviewer", ["review", "return"]),
    "Direction": ("reviewer", ["approve", "return"]),
    "Lecture": ("viewer", []),
}
READER_FIELDS = {
    "planning.scenario": ["code", "label", "start_date", "end_date"],
    "planning.budget_line": ["plan_type", "amount", "currency_code"],
}


class SetupError(ValueError):
    """Fixed messages only, safe to display."""


def validate_paths(source, *, new=False):
    if (os.name != "posix" or os.getenv("DIAVIFIN_DEPLOYMENT_MODE", "local") != "local"
            or os.getenv("DIAVIFIN_DB_MODE", "sqlite") != "sqlite"
            or os.getenv("DATABASE_URL") or os.getenv("DIAVIFIN_CLOUD_MIRROR", "0") != "0"
            or any(v and k.startswith("DIAVIFIN_") and k.endswith(("_URL", "_READER_CONFIG"))
                   for k, v in os.environ.items())):
        raise SetupError("Utiliser une console locale SQLite sans URL de base de données.")
    folder = private_path(source.parent, directory=True)
    key = private_path(os.environ.get("DIAVIFIN_ARCHIVE_KEY_FILE", ""))
    private_path(key.parent, directory=True)
    if (source.suffix != ".sqlite3" or c.ROOT in source.parents or c.ROOT in key.parents
            or key == source or folder in key.parents or key.parent in source.parents):
        raise SetupError("Séparer le registre et la clé dans deux répertoires privés hors du projet.")
    mfa.key()
    if any(os.path.lexists(str(source) + suffix) for suffix in ("-journal", "-shm", "-wal")):
        raise SetupError("Fichier SQLite en cours d’utilisation ou à restaurer.")
    if new:
        if os.path.lexists(source):
            raise SetupError("La destination existe déjà.")
    else:
        private_path(source)


@contextmanager
def local_engine(path, mode):
    def connect():
        db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=5)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        if mode == "ro":
            db.execute("PRAGMA query_only=ON")
        return db

    engine = create_engine("sqlite://", creator=connect, hide_parameters=True)
    try:
        yield engine
    finally:
        engine.dispose()


def policies(slot):
    role, actions = ROLES[slot]
    family = write_access.catalog()[0]["planning.scenario"]
    read = (read_access.canonical("filtered", READER_FIELDS, True) if role == "viewer"
            else read_access.canonical("full", {}, True))
    return read, write_access.canonical({family: actions} if actions else {}, [])


def budget_rules(actors):
    return workflow_builder.canonical({"planning.scenario": {
        "reviewers": [actors["Contrôle"]], "approvers": [actors["Direction"]], "distinct": True,
    }})


def verify_roster(conn):
    """Check exact initial grants, including denials, before enrolling or loading a prepared file."""
    admins = set(conn.scalars(select(c.users.c.id).where(c.users.c.admin.is_(True))))
    if len(admins) != 1 or conn.execute(select(c.users.c.id).where(c.users.c.active.is_(False))).first():
        raise SetupError("Administration ou statut de compte incohérent.")
    assigned = {}
    for wid in conn.scalars(select(c.spaces.c.id)):
        actors = {}
        for member in access_matrix.roster(conn, wid):
            uid = member["id"]
            read, write = (access_matrix.raw_policy(conn, table, wid, uid)
                           for table in (c.read_policies, c.write_policies))
            if member["admin"] or not read or not write:
                raise SetupError("Affectation ou politique manquante.")
            pair = json.loads(read), json.loads(write)
            slot = next((name for name, (role, _) in ROLES.items()
                         if role == member["role"] and policies(name) == pair), None)
            if not slot or slot in actors or assigned.setdefault(uid, slot) != slot:
                raise SetupError("Les droits initiaux ont changé.")
            actors[slot] = uid
        rule = workflow_builder.current(conn, wid)
        if (not {"Préparation", "Contrôle", "Direction"} <= actors.keys()
                or rule["version"] != 1 or rule["actor_id"] not in admins
                or rule["rules"] != budget_rules(actors)):
            raise SetupError("Le circuit doit séparer préparation, contrôle et approbation.")
    if not assigned or admins | set(assigned) != set(conn.scalars(select(c.users.c.id))):
        raise SetupError("Des comptes restent sans affectation.")


def check_blank_workspaces(src):
    allowed = {
        "pilot_users", "pilot_workspaces", "pilot_memberships", "pilot_versions",
        "pilot_read_policies", "pilot_write_policies", "pilot_workflow_policies",
        "pilot_admin_events", "pilot_mfa_credentials", "pilot_record_checkpoints",
    }
    for table in c.meta.sorted_tables:
        if table.name not in allowed and src.execute(select(table).limit(1)).first():
            raise ValueError("Non-administrative source data refused")
    for table in (c.spaces, c.versions):
        for row in src.execute(select(table)).mappings():
            if row["revision"] != 0 or json.loads(row["state"]) != c.empty_state():
                raise ValueError("Only new workspaces without activity are permitted")
            if table is c.spaces and (row["company_id"] is not None or json.loads(row["editors"]) != {}):
                raise ValueError("Workspace already assigned")


def verify_preparation_schema(conn):
    if (conn.exec_driver_sql("PRAGMA application_id").scalar_one() != APPLICATION_ID
            or conn.exec_driver_sql("SELECT 1 FROM sqlite_schema WHERE type IN ('trigger','view')").first()):
        raise SetupError("Source de préparation non reconnue.")


def clean_accounts(src):
    """Enforce the same initial roster contract for inspection, loading and readback."""
    if src.dialect.name == "sqlite":
        verify_preparation_schema(src)
    elif src.dialect.name != "postgresql":
        raise SetupError("Type de registre non reconnu.")
    # PostgreSQL has no SQLite application_id. The loader still rechecks the
    # roster after transferring the separately verified SQLite source.
    check_blank_workspaces(src)
    verify_roster(src)
    if not all(account_checks(src).values()):
        raise ValueError("MFA, explicit policies and budget routing required")


def inspect_source(source):
    """Read-only preflight, including previously enrolled factors under this key."""
    validate_paths(source)
    with local_engine(source, "ro") as db, db.connect() as conn:
        conn.exec_driver_sql("BEGIN")
        verify_preparation_schema(conn)
        exact_schema(conn)
        counts = coverage(conn)
        pending = counts["active_without_mfa"]
        if pending:
            check_blank_workspaces(conn)
            verify_roster(conn)
        else:
            clean_accounts(conn)
        verify(conn.connection.driver_connection)
        return dict(accounts=counts["active_accounts"], workspaces=counts["workspaces"],
                    mfa_pending=pending, ready_for_loader_check=not pending,
                    business_data_imported=False, production_authorized=False)


def ask_account(conn, slot, known, admin=None):
    try:
        login = c.clean_login(input(f"{slot} — identifiant personnel : "))
    except c.HTTPException as exc:
        raise SetupError("Identifiant invalide. Saisir de 3 à 80 caractères, sans espaces.") from exc
    if login in known:
        previous, uid = known[login]
        if previous != slot:
            raise SetupError("Les fonctions doivent être confiées à des comptes distincts.")
        if input("Réutiliser ce compte pour ce dossier supplémentaire (OUI) ? ") != "OUI":
            raise SetupError("Création annulée.")
        return uid
    name = input("Nom complet : ").strip()
    if not 1 <= len(name) <= 160 or not name.isprintable():
        raise SetupError("Nom invalide.")
    password = getpass.getpass("Mot de passe personnel (12 à 256 caractères) : ")
    if not 12 <= len(password) <= 256:
        raise SetupError("Utiliser un mot de passe de 12 à 256 caractères.")
    if password != getpass.getpass("Confirmer le mot de passe : "):
        raise SetupError("Les mots de passe diffèrent.")
    account = c.account_values(login, name, password, admin=admin is None)
    conn.execute(insert(c.users).values(**account))
    uid = account["id"]
    c.admin_event(conn, admin or uid, "create_user", uid)
    known[login] = slot, uid
    return uid


def prepare_workspace(conn, admin, label, known, reader):
    wid = c.initialize_workspace(conn, label, admin)
    actors = {}
    for slot, (role, _) in ROLES.items():
        if role == "viewer" and not reader:
            continue
        uid = actors[slot] = ask_account(conn, slot, known, admin)
        conn.execute(insert(c.members).values(workspace_id=wid, user_id=uid, role=role))
        c.admin_event(conn, admin, "membership", f"{wid}:{uid}:{role}")
        access_matrix.store_policies(conn, wid, uid, admin, *policies(slot))
    workflow_builder.append_policy(conn, wid, admin, 1, 0, budget_rules(actors), "Initialisation du circuit budgétaire")


def create_source(source, *, workspaces=1, reader=False):
    """Build and re-read a private scratch file before publishing without overwrite."""
    validate_paths(source, new=True)
    if workspaces < 1:
        raise SetupError("Prévoir au moins un dossier.")
    with tempfile.TemporaryDirectory(dir=source.parent) as tmp:
        tmpfile = Path(tmp) / "setup.sqlite3"
        tmpfile.touch(mode=0o600, exist_ok=False)
        with local_engine(tmpfile, "rw") as db, db.begin() as conn:
            conn.exec_driver_sql(f"PRAGMA application_id={APPLICATION_ID}")
            c.meta.create_all(conn)
            known, labels = {}, set()
            admin = ask_account(conn, "Administration", known)
            for i in range(workspaces):
                label = input(f"Dossier {i+1}/{workspaces} — libellé : ").strip()
                if not 1 <= len(label) <= 160 or not label.isprintable() or label.casefold() in labels:
                    raise SetupError("Libellé de dossier vide, trop long ou déjà utilisé.")
                labels.add(label.casefold())
                prepare_workspace(conn, admin, label, known, reader)
        result = inspect_source(tmpfile)
        validate_paths(source, new=True)
        os.link(tmpfile, source)
    return result


def enroll_one(source):
    inspect_source(source)
    with local_engine(source, "rw") as db:
        mfa.enroll_console(input("Identifiant personnel : "), db)
    return inspect_source(source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Chemin absolu du registre .sqlite3")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--create", action="store_true", help="Préparer un registre neuf")
    group.add_argument("--enroll", action="store_true", help="Activer le MFA d’un compte")
    group.add_argument("--check", action="store_true", help="Vérifier en lecture seule (par défaut)")
    parser.add_argument("--workspaces", type=int, help="Nombre de dossiers à créer (1 par défaut)")
    parser.add_argument("--reader", action="store_true", help="Ajouter un lecteur filtré par dossier")
    args = parser.parse_args()
    if not args.create and (args.workspaces is not None or args.reader):
        parser.error("--reader et --workspaces sont réservés à --create")
    os.umask(0o077)
    try:
        if args.create or args.enroll:
            if not all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)):
                raise SetupError("Une console privée interactive est obligatoire.")
            warnings.simplefilter("error", getpass.GetPassWarning)
        if args.create:
            print("Administration séparée. Trois intervenants en lecture complète par dossier.")
            print("Les actions d’écriture sont limitées à la famille budgétaire 17.")
            result = create_source(args.source, workspaces=1 if args.workspaces is None else args.workspaces,
                                   reader=args.reader)
        elif args.enroll:
            result = enroll_one(args.source)
        else:
            result = inspect_source(args.source)
        print(json.dumps(result))
        return 0 if args.create or args.enroll or result["ready_for_loader_check"] else 1
    except (Exception, KeyboardInterrupt) as exc:
        error = str(exc) if isinstance(exc, SetupError) else "Contrôler la saisie, la clé et le registre privé."
        print(json.dumps(dict(error=error, error_type=type(exc).__name__, production_authorized=False),
                         ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
