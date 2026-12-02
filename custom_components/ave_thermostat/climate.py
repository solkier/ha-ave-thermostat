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

        # Auto-discovery da pacchetti DL / GC se contengono nomi stanze/dispositivi
        if cmd == "IOT" and len(parts) >= 3:
            sub = parts[1].decode("latin1").upper()
            if sub in ("DL", "GC"):
                self._parse_discovery_frame(parts[2:])
                return

        hex_data = parts[-1].decode("ascii", errors="ignore").upper()
        if len(hex_data) < 16:
            return

        # Filtra solo i frame reali del termostato prima di creare dispositivi
        is_thermostat_frame = (
            hex_data.startswith("B809FF01")
            or (hex_data.startswith("781D") and len(hex_data) >= 48)
            or (hex_data.startswith("7818") and len(hex_data) >= 48)
            or (hex_data.startswith("6819") and len(hex_data) >= 52)
            or hex_data.startswith("4809")
        )
        if not is_thermostat_frame:
            return

        # Nei pacchetti B809FF01 l'indirizzo del termostato è ai byte 4-5 (hex 8:12)
        if hex_data.startswith("B809FF01"):
            dev_addr = hex_data[8:12]
        else:
            dev_addr = hex_data[4:8]

        if dev_addr in ("0000", "FFFF", "FF01"):
            return

        device = self._get_or_create_device(dev_addr)
        updated = False

        # 1. Temperatura ambiente breve (B809FF01...)
        if hex_data.startswith("B809FF01"):
            val = int(hex_data[12:16], 16) / 10.0
            if 0.0 <= val <= 50.0:
                device.current_temperature = val
                updated = True

        # 2. Telemetria estesa (781D0101...: Tmeas, Hmeas, Tsens, Tcpu)
        elif hex_data.startswith("781D"):
            t_val = int(hex_data[22:26], 16) / 10.0
            h_val = int(hex_data[26:28], 16)
            sp_val = int(hex_data[28:32], 16) / 10.0
            cpu_val = int(hex_data[46:48], 16)
            if 0.0 <= t_val <= 50.0:
                device.current_temperature = t_val
            if 0 <= h_val <= 100:
                device.current_humidity = h_val
            if 5.0 <= sp_val <= 40.0:
                device.target_temperature = sp_val
            if 0 <= cpu_val <= 100:
                device.cpu_temperature = cpu_val
            updated = True

        # 3. Pacchetto stato setpoint (7818...)
        elif hex_data.startswith("7818"):
            val = int(hex_data[42:46], 16) / 10.0
            if 5.0 <= val <= 40.0:
                device.target_temperature = val
            updated = True

        # 4. Pacchetto parametri completi (6819...)
        elif hex_data.startswith("6819"):
            device.cmd_params_prefix = hex_data[:44]
            flags = int(hex_data[-8:-6], 16)
            device.flags_byte = flags
            device.splits_byte = int(hex_data[-6:-4], 16)
            device.is_on = not bool(flags & 0x04)
            device.child_lock = bool(flags & 0x02)
            device.window_control = bool(flags & 0x08)
            device.night_reduction = bool(flags & 0x40)
            device.season = "Estate" if (flags & 0x01) else "Inverno"
            updated = True

        # 5. Stato finestra aperta/chiusa (4809...)
        elif hex_data.startswith("4809"):
            win_byte = int(hex_data[12:14], 16)
            device.window_open = win_byte == 0x02
            updated = True

        if updated:
            device.notify()
