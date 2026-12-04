import argparse

import psycopg


def main():
    parser = argparse.ArgumentParser(description="Назначить тимлида по почте аккаунта")
    parser.add_argument("email")
    args = parser.parse_args()
    with psycopg.connect() as db:
        account = db.execute(
            "UPDATE users SET can_start_project = true WHERE email = %s RETURNING display_name",
            (args.email.strip().casefold(),),
        ).fetchone()
        if account is None:
            parser.exit(1, "Аккаунт с такой почтой не найден.\n")
    print(f"{account[0]} теперь может создавать проекты.")


if __name__ == "__main__":
    main()
