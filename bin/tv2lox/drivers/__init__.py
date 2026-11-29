from .base import DriverError, PairingRequired, TVDriver  # noqa: F401


def create_driver(cfg, store):
    brand = cfg.get("brand", "").lower()
    if brand == "philips":
        from .philips import PhilipsTV

        return PhilipsTV(cfg, store)
    if brand == "panasonic":
        from .panasonic import PanasonicTV

        return PanasonicTV(cfg, store)
    if brand == "samsung":
        from .samsung import SamsungTV

        return SamsungTV(cfg, store)
    raise DriverError("Unsupported brand: %s" % brand)


BRANDS = ("panasonic", "philips", "samsung")
