The engine package: the sole producer of verdict values (RB-14, spec §19.4).

Only this package may produce verdict values (verdict lock, spec §19.4):
the RB-17 guard test will verify mechanically that no module outside it
imports the verdict types. The built-in static engine lives here;
external tool runners join it in later milestones.

