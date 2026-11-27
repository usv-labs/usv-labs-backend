"""Fill the database with fictional mock data for development and the lab demo.

    uv run python -m scripts.seed            # only into an empty database
    uv run python -m scripts.seed --reset    # wipe all app data first, then seed

All dates are relative to today, so the calendar always has upcoming bookings.
Every seeded account uses the dev-only password in DEV_PASSWORD.
"""

import argparse
import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text

from app.core.enums import (
    NotificationType,
    ReservationStatus,
    UserRole,
    WaitlistStatus,
)
from app.core.security import auth_handler
from app.database.db import async_session_maker, engine
from app.database.models import (
    Equipment,
    Laboratory,
    LaboratoryEquipment,
    LaboratoryPhoto,
    Notification,
    NotificationPreference,
    Penalty,
    RecurringSeries,
    Reservation,
    User,
    WaitlistEntry,
)

DEV_PASSWORD = "parola-dev-123"  # local development only
TZ = ZoneInfo("Europe/Bucharest")
TODAY = datetime.now(TZ).date()
NOW = datetime.now(UTC)

APP_TABLES = [
    "waitlist_entries",
    "penalties",
    "notifications",
    "notification_preferences",
    "reservations",
    "recurring_series",
    "laboratory_photos",
    "laboratory_equipment",
    "equipment",
    "laboratories",
    "user_sessions",
    "users",
]

# ------------------------------------------------------------------ static data
# (email, full name, role) – fictional people
USERS = [
    ("admin.laboratoare@usv.ro", "Administrator Laboratoare", UserRole.ADMIN),
    ("andrei.ionescu@usv.ro", "Andrei Ionescu", UserRole.PROFESSOR),
    ("elena.munteanu@usv.ro", "Elena Munteanu", UserRole.PROFESSOR),
    ("radu.petrescu@usv.ro", "Radu Petrescu", UserRole.PROFESSOR),
    ("cristina.olaru@usv.ro", "Cristina Olaru", UserRole.PROFESSOR),
    ("mihai.rusu@student.usv.ro", "Mihai Rusu", UserRole.STUDENT),
    ("ioana.lungu@student.usv.ro", "Ioana Lungu", UserRole.STUDENT),
    ("vlad.ciobanu@student.usv.ro", "Vlad Ciobanu", UserRole.STUDENT),
    ("ana.moraru@student.usv.ro", "Ana Moraru", UserRole.STUDENT),
    ("tudor.cozma@student.usv.ro", "Tudor Cozma", UserRole.STUDENT),
    ("maria.hutanu@student.usv.ro", "Maria Huțanu", UserRole.STUDENT),
    ("andreea.bejan@student.usv.ro", "Andreea Bejan", UserRole.STUDENT),
    ("stefan.apetrei@student.usv.ro", "Ștefan Apetrei", UserRole.STUDENT),
    ("diana.florea@student.usv.ro", "Diana Florea", UserRole.STUDENT),
    ("paul.grigore@student.usv.ro", "Paul Grigore", UserRole.STUDENT),
]

# code, name, building, room, capacity, open, close, description
LABS = [
    ("C201", "Laboratorul de Robotică", "Corp C", "201", 20, 8, 22,
     "Brațe robotice și platforme mobile pentru proiecte de automatizare."),
    ("C203", "Laboratorul de Electronică", "Corp C", "203", 24, 8, 20,
     "Posturi de lucru cu osciloscoape și surse de alimentare."),
    ("C105", "Laboratorul de Rețele de Calculatoare", "Corp C", "105", 28, 8, 22,
     "Echipamente de rețea pentru configurare și testare."),
    ("D104", "Laboratorul de Calcul de Înaltă Performanță", "Corp D", "104", 16, 8, 22,
     "Acces la clusterul universității și stații grafice."),
    ("E012", "Laboratorul de Biologie Celulară", "Corp E", "012", 12, 9, 18,
     "Microscoape și hotă cu flux laminar."),
    ("A310", "Laboratorul de Chimie Analitică", "Corp A", "310", 18, 8, 20,
     "Spectrofotometre și balanțe analitice."),
    ("A118", "Laboratorul de Fizică Aplicată", "Corp A", "118", 40, 8, 18,
     "Bancuri optice și montaje pentru experimente de mecanică și optică."),
    ("B112", "Laboratorul de Rețele Wireless", "Corp B", "112", 24, 8, 20,
     "Puncte de acces și analizoare pentru măsurători radio."),
    ("B204", "Laboratorul de Sisteme Încorporate", "Corp B", "204", 20, 8, 22,
     "Plăci de dezvoltare cu microcontrolere și depanatoare JTAG."),
    ("C110", "Laboratorul de Automatică", "Corp C", "110", 18, 8, 20,
     "Automate programabile și standuri pentru reglare automată."),
    ("C302", "Laboratorul de Inteligență Artificială", "Corp C", "302", 26, 8, 22,
     "Servere cu GPU pentru antrenarea modelelor de învățare automată."),
    ("D210", "Laboratorul de Grafică pe Calculator", "Corp D", "210", 30, 9, 21,
     "Stații grafice cu monitoare calibrate și tablete grafice."),
    ("D301", "Laboratorul de Securitate Cibernetică", "Corp D", "301", 22, 8, 22,
     "Rețea izolată cu firewall-uri pentru exerciții de atac și apărare."),
    ("E105", "Laboratorul de Microbiologie", "Corp E", "105", 14, 9, 17,
     "Incubatoare, autoclavă și microscoape pentru culturi microbiene."),
]  # fmt: skip

EQUIPMENT = [
    ("Braț robotic", "Braț robotic cu 6 axe"),
    ("Robot mobil", "Platformă mobilă cu senzori LiDAR"),
    ("Osciloscop", "Osciloscop digital cu 4 canale"),
    ("Sursă de alimentare", "Sursă reglabilă de laborator"),
    ("Generator de semnal", "Generator de funcții 25 MHz"),
    ("Router", "Router administrabil pentru laborator"),
    ("Switch", "Switch administrabil cu 24 de porturi"),
    ("Stație grafică", "Stație de lucru cu GPU dedicat"),
    ("Microscop", "Microscop optic cu cameră"),
    ("Hotă cu flux laminar", None),
    ("Spectrofotometru", "Spectrofotometru UV-VIS"),
    ("Balanță analitică", "Precizie 0,1 mg"),
    ("Banc optic", "Banc optic de 1,5 m cu suporți și lentile"),
    ("Laser He-Ne", "Laser heliu-neon de 5 mW"),
    ("Punct de acces Wi-Fi", "Punct de acces Wi-Fi 6 administrabil"),
    ("Analizor de spectru", "Analizor de spectru până la 6 GHz"),
    ("Placă de dezvoltare", "Placă cu microcontroler ARM Cortex-M4"),
    ("Depanator JTAG", "Programator și depanator JTAG/SWD"),
    ("Automat programabil", "PLC cu module de intrări și ieșiri"),
    ("Stand de automatizare", "Stand pentru reglarea temperaturii și a nivelului"),
    ("Server GPU", "Server cu 4 plăci GPU pentru învățare automată"),
    ("Monitor calibrat", "Monitor 4K calibrat pentru culoare"),
    ("Tabletă grafică", "Tabletă grafică cu stilou sensibil la presiune"),
    ("Firewall", "Firewall hardware pentru rețeaua izolată"),
    ("Incubator", "Incubator cu temperatură controlată"),
    ("Autoclavă", "Autoclavă pentru sterilizare"),
]

LAB_EQUIPMENT = {
    "C201": {"Braț robotic": 1, "Robot mobil": 3, "Stație grafică": 2},
    "C203": {"Osciloscop": 3, "Sursă de alimentare": 6, "Generator de semnal": 4},
    "C105": {"Router": 8, "Switch": 4, "Stație grafică": 14},
    "D104": {"Stație grafică": 8},
    "E012": {"Microscop": 2, "Hotă cu flux laminar": 1},
    "A310": {"Spectrofotometru": 2, "Balanță analitică": 4},
    "A118": {"Banc optic": 6, "Laser He-Ne": 4, "Osciloscop": 4},
    "B112": {"Punct de acces Wi-Fi": 6, "Analizor de spectru": 2, "Router": 4},
    "B204": {"Placă de dezvoltare": 20, "Depanator JTAG": 10, "Osciloscop": 4,
             "Sursă de alimentare": 10},
    "C110": {"Automat programabil": 8, "Stand de automatizare": 4},
    "C302": {"Server GPU": 2, "Stație grafică": 12},
    "D210": {"Stație grafică": 15, "Monitor calibrat": 15, "Tabletă grafică": 10},
    "D301": {"Firewall": 2, "Switch": 3, "Router": 3, "Stație grafică": 11},
    "E105": {"Incubator": 3, "Autoclavă": 1, "Microscop": 7, "Hotă cu flux laminar": 2},
}  # fmt: skip


# ------------------------------------------------------------------ helpers
def at(day_offset: int, hhmm: str) -> datetime:
    """Local (Bucharest) wall-clock time `day_offset` days from today."""
    hour, minute = map(int, hhmm.split(":"))
    return datetime.combine(TODAY + timedelta(days=day_offset), time(hour, minute), TZ)


def username_of(email: str) -> str:
    return email.split("@")[0]


@dataclass
class R:
    """Shorthand for one hand-written reservation."""

    lab: str
    user: str  # email local part
    day: int
    start: str
    end: str
    people: int
    purpose: str
    status: ReservationStatus
    reviewer: str | None = None
    reason: str | None = None
    cancelled_hours_before: int | None = None  # for CANCELLED


S = ReservationStatus
RESERVATIONS = [
    # ---- professors: direct bookings (APPROVED without review)
    R("C203", "elena.munteanu", 1, "14:00", "16:00", 22, "Laborator Electronică Analogică", S.APPROVED),
    R("C203", "elena.munteanu", 3, "08:00", "10:00", 22, "Laborator Electronică Analogică", S.APPROVED),
    R("D104", "radu.petrescu", 1, "10:00", "12:00", 14, "Calcul paralel – lucrarea 4", S.APPROVED),
    R("D104", "radu.petrescu", 4, "10:00", "12:00", 14, "Calcul paralel – lucrarea 5", S.APPROVED),
    R("E012", "cristina.olaru", 2, "09:00", "11:00", 10, "Culturi celulare – laborator", S.APPROVED),
    R("A310", "cristina.olaru", 5, "12:00", "14:00", 16, "Analiză spectrofotometrică", S.APPROVED),
    R("C201", "andrei.ionescu", 0, "16:00", "18:00", 12, "Consultații proiect robotică", S.APPROVED),
    # ---- students: pending requests (waiting for a professor)
    R("C201", "mihai.rusu", 3, "16:00", "18:00", 3, "Proiect de licență – testare braț robotic", S.PENDING),
    R("D104", "ioana.lungu", 4, "12:00", "13:30", 2, "Antrenare model ML pe cluster", S.PENDING),
    R("C105", "tudor.cozma", 2, "18:00", "20:00", 4, "Pregătire concurs de rețelistică", S.PENDING),
    R("E012", "ana.moraru", 3, "14:00", "15:30", 2, "Observații microscop – temă", S.PENDING),
    R("C203", "stefan.apetrei", 5, "16:00", "18:00", 3, "Montaj amplificator – proiect", S.PENDING),
    R("A310", "diana.florea", 6, "10:00", "11:00", 2, "Calibrare balanță pentru proiect", S.PENDING),
    # ---- students: approved requests
    R("D104", "vlad.ciobanu", 2, "18:00", "20:00", 4, "Proiect echipă – randare 3D", S.APPROVED, "andrei.ionescu"),
    R("C201", "maria.hutanu", 1, "18:00", "19:30", 2, "Calibrare senzori robot mobil", S.APPROVED, "andrei.ionescu"),
    R("C105", "andreea.bejan", 4, "16:00", "18:00", 3, "Configurare VLAN-uri – proiect", S.APPROVED, "radu.petrescu"),
    R("A310", "paul.grigore", 2, "14:00", "16:00", 2, "Determinări pH – lucrare de an", S.APPROVED, "cristina.olaru"),
    # ---- students: rejected requests
    R("C203", "mihai.rusu", 1, "15:00", "16:00", 2, "Măsurători pentru temă", S.REJECTED, "elena.munteanu",
      "Laboratorul este rezervat pentru curs în acel interval."),
    R("E012", "tudor.cozma", 2, "17:00", "18:00", 2, "Probă practică", S.REJECTED, "cristina.olaru",
      "Laboratorul este în mentenanță în acel interval."),
    # ---- cancellations (late one -> penalty)
    R("C201", "ioana.lungu", 0, "18:00", "19:00", 2, "Test senzori robot mobil", S.CANCELLED, "andrei.ionescu",
      cancelled_hours_before=6),
    R("C105", "ana.moraru", 6, "12:00", "13:00", 2, "Exercițiu subnetare", S.CANCELLED, "radu.petrescu",
      cancelled_hours_before=72),
    # ---- history
    R("C203", "andrei.ionescu", -7, "10:00", "12:00", 20, "Laborator Electronică Digitală", S.COMPLETED),
    R("C105", "radu.petrescu", -6, "08:00", "10:00", 26, "Laborator Rețele – lucrarea 3", S.COMPLETED),
    R("E012", "cristina.olaru", -5, "09:00", "11:00", 10, "Culturi celulare – laborator", S.COMPLETED),
    R("D104", "vlad.ciobanu", -3, "16:00", "18:00", 3, "Proiect echipă – randare 3D", S.COMPLETED, "andrei.ionescu"),
    R("A310", "paul.grigore", -4, "10:00", "12:00", 2, "Determinări pH – lucrare de an", S.COMPLETED, "cristina.olaru"),
    R("D104", "diana.florea", -2, "09:00", "10:00", 2, "Consultație proiect", S.EXPIRED),
    R("C201", "stefan.apetrei", -1, "12:00", "13:00", 2, "Test motor pas cu pas", S.EXPIRED),
    # ---- new labs: a few bookings so their calendars aren't empty
    R("B204", "elena.munteanu", 2, "10:00", "12:00", 18, "Sisteme încorporate – lucrarea 2", S.APPROVED),
    R("B204", "vlad.ciobanu", 3, "16:00", "18:00", 3, "Proiect – controler pentru senzori", S.PENDING),
    R("C302", "radu.petrescu", 1, "12:00", "14:00", 24, "Învățare automată – laborator", S.APPROVED),
    R("C302", "ioana.lungu", 2, "18:00", "20:00", 2, "Antrenare rețea neuronală – licență", S.APPROVED,
      "radu.petrescu"),
    R("C302", "maria.hutanu", 4, "14:00", "16:00", 3, "Proiect echipă – clasificare imagini", S.PENDING),
    R("D210", "andrei.ionescu", 3, "10:00", "12:00", 28, "Grafică pe calculator – lucrarea 3", S.APPROVED),
    R("D210", "andreea.bejan", 5, "15:00", "17:00", 2, "Modelare 3D – temă", S.PENDING),
]  # fmt: skip

# (lab, professor, weekday offset from today, start, end, weeks, purpose, people)
SERIES = [
    ("C201", "andrei.ionescu", 2, "10:00", "12:00", 4, "Laborator Robotică – grupa 3144a", 18),
    ("C105", "radu.petrescu", 1, "14:00", "16:00", 6, "Laborator Rețele – grupa 3143b", 26),
]  # fmt: skip


class OverlapError(RuntimeError):
    pass


def check_no_overlap(rows: list[Reservation]) -> None:
    """Fail fast with a readable message instead of the DB's EXCLUDE error."""
    approved = sorted(
        (r for r in rows if r.status == S.APPROVED),
        key=lambda r: (r.laboratory_id, r.start_at),
    )
    for a, b in zip(approved, approved[1:], strict=False):
        if a.laboratory_id == b.laboratory_id and b.start_at < a.end_at:
            raise OverlapError(f"approved overlap: {a.purpose!r} / {b.purpose!r}")


# ------------------------------------------------------------------ seeding
async def seed(reset: bool) -> None:
    async with async_session_maker() as session:
        if reset:
            await session.execute(text(f"TRUNCATE {', '.join(APP_TABLES)} CASCADE"))
        elif await session.scalar(select(func.count()).select_from(User)):
            raise SystemExit("database already has users; rerun with --reset")

        hashed = auth_handler.hash_password(DEV_PASSWORD)
        users = {
            username_of(email): User(
                username=username_of(email),
                email=email,
                display_name=name,
                role=role,
                hashed_password=hashed,
                is_verified=True,
            )
            for email, name, role in USERS
        }
        session.add_all(users.values())

        labs = {
            code: Laboratory(
                code=code,
                name=name,
                building=building,
                room=room,
                capacity=capacity,
                open_time=time(opens),
                close_time=time(closes),
                description=description,
                model_3d_url=f"/media/models/{code.lower()}.glb",
            )
            for code, name, building, room, capacity, opens, closes, description in LABS
        }
        equipment = {name: Equipment(name=name, description=d) for name, d in EQUIPMENT}
        session.add_all([*labs.values(), *equipment.values()])
        await session.flush()  # assign ids

        for code, items in LAB_EQUIPMENT.items():
            for name, qty in items.items():
                session.add(
                    LaboratoryEquipment(
                        laboratory_id=labs[code].id,
                        equipment_id=equipment[name].id,
                        quantity=qty,
                    )
                )
        for lab in labs.values():
            for i, caption in enumerate(["Vedere generală", "Posturi de lucru"]):
                session.add(
                    LaboratoryPhoto(
                        laboratory_id=lab.id,
                        url=f"/media/labs/{lab.code.lower()}-{i + 1}.jpg",
                        caption=caption,
                        sort_order=i,
                    )
                )

        reservations: list[Reservation] = []

        # recurring series + one APPROVED reservation per week
        for code, prof, offset, start, end, weeks, purpose, people in SERIES:
            first = TODAY + timedelta(days=offset)
            series = RecurringSeries(
                laboratory_id=labs[code].id,
                professor_id=users[prof].id,
                day_of_week=first.isoweekday(),
                start_time=time.fromisoformat(start),
                end_time=time.fromisoformat(end),
                start_date=first,
                end_date=first + timedelta(weeks=weeks - 1),
            )
            session.add(series)
            await session.flush()
            for week in range(weeks):
                day = offset + 7 * week
                reservations.append(
                    Reservation(
                        laboratory_id=labs[code].id,
                        user_id=users[prof].id,
                        series_id=series.id,
                        start_at=at(day, start),
                        end_at=at(day, end),
                        participants=people,
                        purpose=purpose,
                        status=S.APPROVED,
                    )
                )

        for r in RESERVATIONS:
            start_at = at(r.day, r.start)
            reviewed_at = None
            if r.reviewer:
                reviewed_at = min(NOW, start_at) - timedelta(days=1)
            cancelled_at = None
            if r.cancelled_hours_before is not None:
                cancelled_at = start_at - timedelta(hours=r.cancelled_hours_before)
            reservations.append(
                Reservation(
                    laboratory_id=labs[r.lab].id,
                    user_id=users[r.user].id,
                    start_at=start_at,
                    end_at=at(r.day, r.end),
                    participants=r.people,
                    purpose=r.purpose,
                    status=r.status,
                    reviewed_by=users[r.reviewer].id if r.reviewer else None,
                    reviewed_at=reviewed_at,
                    rejection_reason=r.reason,
                    cancelled_at=cancelled_at,
                )
            )

        check_no_overlap(reservations)
        session.add_all(reservations)
        await session.flush()

        # penalties: cancelled less than 24 h before the start
        for res in reservations:
            if (
                res.status == S.CANCELLED
                and res.start_at - res.cancelled_at < timedelta(hours=24)
            ):
                session.add(
                    Penalty(
                        user_id=res.user_id,
                        reservation_id=res.id,
                        reason="Anulare cu mai puțin de 24 de ore înainte",
                        valid_from=res.cancelled_at.astimezone(TZ).date(),
                        valid_until=res.cancelled_at.astimezone(TZ).date()
                        + timedelta(days=7),
                    )
                )

        # notifications for students whose requests were answered / cancelled
        lab_code = {lab.id: lab.code for lab in labs.values()}
        students = {u.id for u in users.values() if u.role == UserRole.STUDENT}
        messages = {
            S.APPROVED: (
                NotificationType.REQUEST_APPROVED,
                "Cererea ta pentru laboratorul {lab} a fost aprobată.",
            ),
            S.REJECTED: (
                NotificationType.REQUEST_REJECTED,
                "Cererea ta pentru laboratorul {lab} a fost respinsă: {reason}",
            ),
            S.CANCELLED: (
                NotificationType.RESERVATION_CANCELLED,
                "Rezervarea ta pentru laboratorul {lab} a fost anulată.",
            ),
        }
        for res in reservations:
            if res.user_id in students and res.status in messages:
                kind, template = messages[res.status]
                session.add(
                    Notification(
                        user_id=res.user_id,
                        reservation_id=res.id,
                        type=kind,
                        message=template.format(
                            lab=lab_code[res.laboratory_id], reason=res.rejection_reason
                        ),
                        is_read=res.status == S.CANCELLED,
                    )
                )
        upcoming = [
            r for r in reservations if r.status == S.APPROVED and r.start_at > NOW
        ]
        for res in sorted(upcoming, key=lambda r: r.start_at)[:3]:
            session.add(
                Notification(
                    user_id=res.user_id,
                    reservation_id=res.id,
                    type=NotificationType.RESERVATION_REMINDER,
                    message=(
                        f"Ai o rezervare în laboratorul {lab_code[res.laboratory_id]}"
                        f" pe {res.start_at.astimezone(TZ):%d.%m la %H:%M}."
                    ),
                )
            )

        # default preferences: everything in-app; e-mail only for request answers
        email_types = {
            NotificationType.REQUEST_APPROVED,
            NotificationType.REQUEST_REJECTED,
            NotificationType.RESERVATION_CANCELLED,
        }
        for user in users.values():
            for kind in NotificationType:
                session.add(
                    NotificationPreference(
                        user_id=user.id, type=kind, email=kind in email_types
                    )
                )

        # waitlist: students waiting for slots that are already taken
        def find(purpose: str) -> Reservation:
            return next(r for r in reservations if r.purpose == purpose)

        for who, purpose, state in [
            ("ioana.lungu", "Proiect echipă – randare 3D", WaitlistStatus.WAITING),
            ("ana.moraru", "Proiect echipă – randare 3D", WaitlistStatus.WAITING),
            ("tudor.cozma", "Laborator Electronică Analogică", WaitlistStatus.WAITING),
            ("diana.florea", "Test senzori robot mobil", WaitlistStatus.NOTIFIED),
        ]:
            target = find(purpose)
            session.add(
                WaitlistEntry(
                    laboratory_id=target.laboratory_id,
                    user_id=users[who].id,
                    start_at=target.start_at,
                    end_at=target.end_at,
                    status=state,
                )
            )
        session.add(
            Notification(
                user_id=users["diana.florea"].id,
                type=NotificationType.WAITLIST_SLOT_FREE,
                message="S-a eliberat un interval în laboratorul C201 pe care îl așteptai.",
            )
        )

        await session.commit()

        counts = {
            table: await session.scalar(text(f"SELECT count(*) FROM {table}"))
            for table in reversed(APP_TABLES)
        }

    await engine.dispose()
    width = max(map(len, counts))
    for table, n in counts.items():
        print(f"{table:<{width}}  {n}")
    print(f"\nlogin: any seeded username or e-mail, password {DEV_PASSWORD!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--reset", action="store_true", help="delete all app data before seeding"
    )
    asyncio.run(seed(parser.parse_args().reset))


if __name__ == "__main__":
    main()
