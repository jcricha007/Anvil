"""Independent proportional thresholds for two plane-stress criteria."""
from math import hypot, isfinite
from .coreweave_screen import screen
from .coreweave_analysis import verified_run
from .coreweave_review import digest


def interaction(stress, values, coupling):
    """Return index and inverse positive load multiplier for Tsai-Wu."""
    if type(coupling) not in (float, int) or not -1 < coupling < 1:
        raise ValueError("Declare F12 divided by sqrt(F11 F22) strictly between -1 and 1.")
    x, y, s = stress
    xt, xc, yt, yc, shear = (values[k] for k in
        ("tension_1", "compression_1", "tension_2", "compression_2", "shear_12"))
    a, b = x/(xt*xc)**.5, y/(yt*yc)**.5
    linear = x*(1/xt-1/xc) + y*(1/yt-1/yc)
    quad = a*a + b*b + 2*coupling*a*b + (s/shear)**2
    root = hypot(linear, 2*quad**.5)
    use = (root+linear)/2 if linear >= 0 else 2*quad/(root-linear)
    if not all(map(isfinite, (use, linear, quad))):
        raise ValueError("Nonfinite interaction result.")
    return linear+quad, use


def envelope(raw, folders, cards, coupling, factor):
    if not cards or set(coupling) != set(cards) or not 1 <= len(folders) <= 16:
        raise ValueError("Supply 1-16 runs and interaction coefficients for all cards.")
    critical, cases = {}, []
    for folder in folders:
        request, result, stored = verified_run(folder)
        if stored != raw or "field" not in result or "drafts" not in result["field"]:
            raise ValueError("Use laminate section fields from the exact active revision.")
        case = digest(request)
        if case in cases:
            raise ValueError("Duplicate load case.")
        cases.append(case)

        def see(station, uid, number, face, card, detail):
            stress = [v*factor for v in face["stress_12_pa"]]
            key = card.material_sha256
            index, use = interaction(stress, card.values_pa, coupling[key])
            for criterion, mode, score, value in (
                    ("maximum_stress", detail["criterion"], detail["utilization"], detail["utilization"]),
                    ("tsai_wu", "interaction", use, index)):
                token = (station["zone"], criterion)
                if token not in critical or score > critical[token]["utilization"]:
                    critical[token] = dict(station, request=case, ply_id=uid, ply=number,
                        face=face["face"], stress_pa=stress, material=key, source=card.source,
                        revision=card.revision, qualification=card.qualification,
                        criterion=criterion, mode=mode, index=value, utilization=score,
                        reserve=1/score if score else None)

        screen(result["field"], cards, factor, observe=see)
    if not critical:
        raise ValueError("No ply stations.")
    return dict(format="cw-failure-1", cases=cases, cards=cards, coupling=coupling, factor=factor,
                zones=list(critical.values()), governing=max(critical.values(), key=lambda r: r["utilization"]))
