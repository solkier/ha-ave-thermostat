    def _parse_message(self, raw: bytes) -> None:
        if b"PING" in raw and self._ws:
            self.hass.async_create_task(self._ws.send_bytes(build_ws_frame("PONG")))
            return

        if b"NAC" in raw:
            _LOGGER.warning(
                "AVE Cloud: gateway occupato (2 connessioni già attive). Chiudi l'app/browser AVE."
            )
            return

        clean = raw.strip(b"\x02\x04").split(b"\x03")[0]
        parts = clean.split(b"\x1d")
        if len(parts) < 2:
            return

        cmd = parts[0].decode("latin1").upper()
        if cmd not in ("ABM", "IOT"):
            return

        if cmd == "IOT" and len(parts) >= 3:
            sub = parts[1].decode("latin1").upper()
            if sub in ("DL", "GC"):
                self._parse_discovery_frame(parts[2:])
                return

        hex_data = parts[-1].decode("ascii", errors="ignore").upper()
        if len(hex_data) < 16:
            return

        is_thermostat_frame = (
            hex_data.startswith("B809FF01")
            or (hex_data.startswith("781D") and len(hex_data) >= 48)
            or (hex_data.startswith("7818") and len(hex_data) >= 48)
            or (hex_data.startswith("6819") and len(hex_data) >= 52)
        )
        if not is_thermostat_frame:
            return

        # Unifica tutto su un unico dispositivo principale
        device = self._get_or_create_device("MAIN")
        updated = False

        if hex_data.startswith("B809FF01"):
            real_id = hex_data[8:12]
            if real_id not in ("0000", "FFFF", "FF01"):
                device.device_id = real_id
                device.mode_prefix = f"98070101{real_id}0002"
            val = int(hex_data[12:16], 16) / 10.0
            if 0.0 <= val <= 50.0:
                device.current_temperature = val
                updated = True

        elif hex_data.startswith("781D"):
            real_id = hex_data[4:8]
            if real_id not in ("0000", "FFFF", "FF01"):
                device.device_id = real_id
                device.mode_prefix = f"98070101{real_id}0002"
            t_val = int(hex_data[22:26], 16) / 10.0
            h_val = int(hex_data[26:28], 16)
            sp_val = int(hex_data[28:32], 16) / 10.0
            if 0.0 <= t_val <= 50.0:
                device.current_temperature = t_val
            if 0 <= h_val <= 100:
                device.current_humidity = h_val
            if 5.0 <= sp_val <= 40.0:
                device.target_temperature = sp_val
            updated = True

        elif hex_data.startswith("7818"):
            val = int(hex_data[42:46], 16) / 10.0
            if 5.0 <= val <= 40.0:
                device.target_temperature = val
            updated = True

        elif hex_data.startswith("6819"):
            device.cmd_params_prefix = hex_data[:44]
            flags = int(hex_data[-8:-6], 16)
            device.flags_byte = flags
            device.splits_byte = int(hex_data[-6:-4], 16)
            device.is_on = not bool(flags & 0x04)
            device.child_lock = bool(flags & 0x02)
            device.season = "Estate" if (flags & 0x01) else "Inverno"
            updated = True

        if updated:
            device.notify()
