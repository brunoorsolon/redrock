from stock.inventory import Inventory


def test_a_transfer_keeps_the_value():
    inventory = Inventory()
    inventory.apply({"n": 1, "type": "receive", "sku": "nut", "qty": 3, "cost": 5})
    inventory.apply({"n": 2, "type": "transfer", "sku": "nut", "qty": 2, "from": "main", "to": "berlin"})
    assert (inventory.value("nut"), inventory.on_hand("nut", "berlin")) == (15, 2)
