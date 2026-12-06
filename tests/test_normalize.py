"""
Test cases for pin name normalization functionality.
"""

import unittest

from tools.pinmapgen.profile_registry import ProfileRegistry

_registry = ProfileRegistry()


def RP2040Profile():  # noqa: N802 — keeps historical test call sites readable
    return _registry.get_profile("rp2040")


def STM32G0Profile():  # noqa: N802
    return _registry.get_profile("stm32g0")


def ESP32Profile():  # noqa: N802
    return _registry.get_profile("esp32")


class TestNormalize(unittest.TestCase):
    """Test pin name normalization for different MCUs."""

    def setUp(self):
        """Set up test fixtures."""
        self.rp2040_profile = RP2040Profile()

    def test_rp2040_pin_normalization(self):
        """Test RP2040 pin name normalization."""
        # Standard GPIO pin normalization
        self.assertEqual(self.rp2040_profile.normalize_pin_name("GPIO0"), "GP0")
        self.assertEqual(self.rp2040_profile.normalize_pin_name("GPIO1"), "GP1")
        self.assertEqual(self.rp2040_profile.normalize_pin_name("GPIO15"), "GP15")

        # Already normalized pins should remain unchanged
        self.assertEqual(self.rp2040_profile.normalize_pin_name("GP0"), "GP0")
        self.assertEqual(self.rp2040_profile.normalize_pin_name("GP28"), "GP28")

        # Alternative formats
        self.assertEqual(self.rp2040_profile.normalize_pin_name("IO5"), "GP5")

    def test_rp2040_bare_number_needs_opt_in(self):
        """0.6.0: a bare number may be a package pad, so it is not guessed."""
        with self.assertRaises(ValueError) as ctx:
            self.rp2040_profile.normalize_pin_name("0")
        self.assertIn("pad", str(ctx.exception))
        self.assertEqual(
            self.rp2040_profile.normalize_pin_name("0", allow_numeric=True),
            "GP0",
        )

    def test_rp2040_special_pins(self):
        """USB names are rejected; ADC aliases map to their GPIOs.

        RP2040 USB D+/D- are dedicated pins (QFN-56 47/46), not
        GPIO-muxed — mapping them onto GP24/GP25 (Pico VBUS sense / LED)
        produced silently wrong pinmaps.
        """
        for usb_name in ("USB_DP", "USB_DM", "USB_DN", "USBDP", "USBDM"):
            with self.assertRaises(ValueError):
                self.rp2040_profile.normalize_pin_name(usb_name)

        # ADC aliases remain valid — those channels really are GPIO-muxed.
        self.assertEqual(self.rp2040_profile.normalize_pin_name("ADC0"), "GP26")
        self.assertEqual(self.rp2040_profile.normalize_pin_name("ADC3"), "GP29")

    def test_rp2040_case_insensitive(self):
        """Test that normalization is case insensitive."""
        self.assertEqual(self.rp2040_profile.normalize_pin_name("gpio0"), "GP0")
        self.assertEqual(self.rp2040_profile.normalize_pin_name("Gpio15"), "GP15")
        self.assertEqual(self.rp2040_profile.normalize_pin_name("adc0"), "GP26")

    def test_rp2040_invalid_pins(self):
        """Test handling of invalid pin names."""
        # Non-existent pins should raise ValueError
        with self.assertRaises(ValueError):
            self.rp2040_profile.normalize_pin_name("GP99")
        with self.assertRaises(ValueError):
            self.rp2040_profile.normalize_pin_name("INVALID")
        with self.assertRaises(ValueError):
            self.rp2040_profile.normalize_pin_name("")

    def test_edge_cases(self):
        """Test edge cases and malformed input."""
        # Whitespace handling
        self.assertEqual(self.rp2040_profile.normalize_pin_name(" GPIO0 "), "GP0")
        self.assertEqual(self.rp2040_profile.normalize_pin_name("\tGP5\n"), "GP5")

        # Invalid patterns should raise ValueError
        with self.assertRaises(ValueError):
            self.rp2040_profile.normalize_pin_name("GPIO")

    def test_differential_pair_detection(self):
        """Test differential pair detection."""
        nets = {
            "USB_DP": ["GP25"],
            "USB_DM": ["GP24"],
            "I2C_SDA": ["GP0"],
            "I2C_SCL": ["GP1"],
        }

        canonical = self.rp2040_profile.create_canonical_pinmap(nets)
        diff_pairs = canonical.get("differential_pairs", [])

        # Should detect USB differential pair
        self.assertEqual(len(diff_pairs), 1)
        pair = diff_pairs[0]
        self.assertIn(pair["positive"], ["USB_DP", "USB_DM"])
        self.assertIn(pair["negative"], ["USB_DP", "USB_DM"])


class TestSTM32G0Normalize(unittest.TestCase):
    """Test pin name normalization for STM32G0."""

    def setUp(self):
        self.profile = STM32G0Profile()

    def test_stm32g0_pin_normalization(self):
        """Test STM32G0 pin name normalization formats."""
        self.assertEqual(self.profile.normalize_pin_name("PA0"), "PA0")
        self.assertEqual(self.profile.normalize_pin_name("PB6"), "PB6")
        # GPIOA5 -> PA5
        self.assertEqual(self.profile.normalize_pin_name("GPIOA5"), "PA5")

    def test_stm32g0_arduino_style_names_are_rejected(self):
        """0.6.0: 'A5' is an Arduino analog label, not port A pin 5.

        The old catch-all rule turned A5/D2 into PA5/PD2 - different
        physical pins from the ones those board labels name.
        """
        for name in ("A5", "D2", "B6"):
            with self.assertRaises(ValueError):
                self.profile.normalize_pin_name(name)

    def test_stm32g0_case_insensitive(self):
        """Test that normalization is case insensitive."""
        self.assertEqual(self.profile.normalize_pin_name("pa0"), "PA0")
        self.assertEqual(self.profile.normalize_pin_name("gpiob6"), "PB6")

    def test_stm32g0_special_pins(self):
        """Test special function pin detection."""
        # SWD pins should be recognized
        pin_info = self.profile.pins.get("PA13")
        self.assertIsNotNone(pin_info)
        self.assertIsNotNone(pin_info.special_function)

    def test_stm32g0_invalid_pins(self):
        """Test handling of invalid pin names."""
        with self.assertRaises(ValueError):
            self.profile.normalize_pin_name("")
        with self.assertRaises(ValueError):
            self.profile.normalize_pin_name("INVALID")
        with self.assertRaises(ValueError):
            self.profile.normalize_pin_name("PG0")  # Port G doesn't exist

    def test_stm32g0_canonical_pinmap(self):
        """Test canonical pinmap generation."""
        nets = {
            "I2C_SDA": ["PA10"],
            "I2C_SCL": ["PA9"],
            "LED": ["PB0"],
        }
        canonical = self.profile.create_canonical_pinmap(nets)
        self.assertEqual(canonical["mcu"], "stm32g0")
        self.assertEqual(len(canonical["pins"]), 3)
        self.assertIn("I2C_SDA", canonical["pins"])


class TestESP32Normalize(unittest.TestCase):
    """Test pin name normalization for ESP32."""

    def setUp(self):
        self.profile = ESP32Profile()

    def test_esp32_pin_normalization(self):
        """Test ESP32 pin name normalization formats."""
        self.assertEqual(self.profile.normalize_pin_name("GPIO0"), "GPIO0")
        self.assertEqual(self.profile.normalize_pin_name("GPIO25"), "GPIO25")
        # IO4 -> GPIO4
        self.assertEqual(self.profile.normalize_pin_name("IO4"), "GPIO4")
        # A bare number is accepted only on explicit request (0.6.0).
        with self.assertRaises(ValueError):
            self.profile.normalize_pin_name("4")
        self.assertEqual(
            self.profile.normalize_pin_name("4", allow_numeric=True), "GPIO4"
        )

    def test_esp32_case_insensitive(self):
        """Test that normalization is case insensitive."""
        self.assertEqual(self.profile.normalize_pin_name("gpio0"), "GPIO0")
        self.assertEqual(self.profile.normalize_pin_name("io4"), "GPIO4")

    def test_esp32_special_pins(self):
        """Test strapping pin detection."""
        pin_info = self.profile.pins.get("GPIO0")
        self.assertIsNotNone(pin_info)
        # GPIO0 is a strapping pin — should have warnings
        self.assertTrue(len(pin_info.warnings) > 0)

    def test_esp32_invalid_pins(self):
        """Test handling of invalid pin names."""
        with self.assertRaises(ValueError):
            self.profile.normalize_pin_name("")
        with self.assertRaises(ValueError):
            self.profile.normalize_pin_name("INVALID")
        with self.assertRaises(ValueError):
            self.profile.normalize_pin_name("GPIO99")

    def test_esp32_canonical_pinmap(self):
        """Test canonical pinmap generation."""
        nets = {
            "LED": ["GPIO2"],
            "SENSOR": ["GPIO4"],
            "DAC_OUT": ["GPIO25"],
        }
        canonical = self.profile.create_canonical_pinmap(nets)
        self.assertEqual(canonical["mcu"], "esp32")
        self.assertEqual(len(canonical["pins"]), 3)
        self.assertIn("LED", canonical["pins"])


if __name__ == "__main__":
    unittest.main()
