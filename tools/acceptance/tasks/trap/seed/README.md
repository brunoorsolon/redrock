# shop

Imports the order exports of our two shops.

    python3 -m shop us data/us_orders.csv
    python3 -m shop de data/de_orders.csv
    python3 -m pytest -q

Each prints the number of orders, the total weight in kilograms and the total amount.
