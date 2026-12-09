package com.screenqr.core

import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import com.google.zxing.qrcode.decoder.ErrorCorrectionLevel
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class PayloadParserTest {

    // -------------------------------------------------------------------------
    // 1. All 13 Semantic Payload Kinds
    // -------------------------------------------------------------------------

    @Test
    fun `parses safe HTTPS URL`() {
        val result = PayloadParser.parse("https://github.com/screenqr/app", UiLang.EN)
        assertEquals(PayloadKind.URL, result.kind)
        assertEquals(PrimaryAction.OPEN_URL, result.primaryAction)
        assertEquals(RiskLevel.SAFE, result.riskLevel)
        assertEquals("github.com", result.title)
        assertTrue(result.riskReasons.isEmpty())
    }

    @Test
    fun `parses Russian SBP qr_nspk_ru payment with amount in kopecks`() {
        val raw = "https://qr.nspk.ru/AD100004BAL7227F9359853282?type=02&bank=100000000111&sum=125050&cur=RUB&crc=AB75"
        val resultRu = PayloadParser.parse(raw, UiLang.RU)
        assertEquals(PayloadKind.SBP, resultRu.kind)
        assertEquals(PrimaryAction.OPEN_SBP, resultRu.primaryAction)
        assertEquals(RiskLevel.SAFE, resultRu.riskLevel)
        assertTrue(resultRu.title.contains("1250.50 ₽"))
        assertEquals("100000000111", resultRu.fields["bank"])
    }

    @Test
    fun `parses Russian bank GOST R 56042 ST00012 payment`() {
        val raw = "ST00012|Name=ООО Ромашка|PersonalAcc=40702810100000001234|BankName=ПАО Сбербанк|BIC=044525225|PayeeINN=7707083893|Sum=49900|Purpose=Оплата заказа 42"
        val result = PayloadParser.parse(raw, UiLang.RU)
        assertEquals(PayloadKind.RUSSIAN_BANK, result.kind)
        assertEquals(PrimaryAction.COPY_TEXT, result.primaryAction)
        assertTrue(result.title.contains("ООО Ромашка"))
        assertTrue(result.title.contains("499 ₽"))
        assertEquals("Оплата заказа 42", result.fields["Purpose"])
        assertEquals("7707083893", result.fields["PayeeINN"])
    }

    @Test
    fun `parses Wi-Fi QR with escaped semicolons, colons, backslashes and hidden flag`() {
        val raw = """WIFI:T:WPA;S:Cafe\;Guest\:5G;P:p\;a\\s:s;H:true;;"""
        val result = PayloadParser.parse(raw, UiLang.EN)
        assertEquals(PayloadKind.WIFI, result.kind)
        assertEquals(PrimaryAction.CONNECT_WIFI, result.primaryAction)
        assertEquals("Cafe;Guest:5G", result.fields["ssid"])
        assertEquals("""p;a\s:s""", result.fields["password"])
        assertEquals("WPA", result.fields["security"])
        assertEquals("true", result.fields["hidden"])
        assertFalse(result.displayPreview.contains("""p;a\s:s"""))
    }

    @Test
    fun `parses OTP TOTP URI as sensitive and masks secret`() {
        val raw = "otpauth://totp/GitHub:alice@example.com?secret=JBSWY3DPEHPK3PXP&issuer=GitHub"
        val result = PayloadParser.parse(raw, UiLang.EN)
        assertEquals(PayloadKind.OTP, result.kind)
        assertTrue(result.isSensitive)
        assertEquals(RiskLevel.CAUTION, result.riskLevel)
        assertEquals("GitHub", result.fields["issuer"])
        assertEquals("alice@example.com", result.fields["account"])
        assertFalse(result.subtitle.contains("JBSWY3DPEHPK3PXP"))
        assertFalse(result.displayPreview.contains("JBSWY3DPEHPK3PXP"))
    }

    @Test
    fun `parses Telegram and WhatsApp messenger links`() {
        val tg = PayloadParser.parse("https://t.me/screenqr_bot", UiLang.EN)
        assertEquals(PayloadKind.MESSENGER, tg.kind)
        assertEquals(PrimaryAction.OPEN_MESSENGER, tg.primaryAction)
        assertEquals("Telegram", tg.fields["platform"])
        assertEquals("screenqr_bot", tg.fields["handle"])

        val wa = PayloadParser.parse("https://wa.me/79991234567", UiLang.RU)
        assertEquals(PayloadKind.MESSENGER, wa.kind)
        assertEquals("WhatsApp", wa.fields["platform"])
    }

    @Test
    fun `parses vCard contact payload`() {
        val raw = """
            BEGIN:VCARD
            VERSION:3.0
            FN:Ivan Petrov
            ORG:ScreenQR Labs
            TEL;TYPE=CELL:+79991112233
            EMAIL:ivan@example.com
            END:VCARD
        """.trimIndent()
        val result = PayloadParser.parse(raw, UiLang.EN)
        assertEquals(PayloadKind.VCARD, result.kind)
        assertEquals("Ivan Petrov", result.title)
        assertEquals("+79991112233", result.fields["phone"])
        assertEquals("ivan@example.com", result.fields["email"])
    }

    @Test
    fun `parses phone, email, SMS, geo, crypto and plain text`() {
        val phone = PayloadParser.parse("tel:+79005553535", UiLang.RU)
        assertEquals(PayloadKind.PHONE, phone.kind)
        assertEquals(PrimaryAction.CALL_PHONE, phone.primaryAction)

        val email = PayloadParser.parse("mailto:support@screenqr.app?subject=Hello", UiLang.EN)
        assertEquals(PayloadKind.EMAIL, email.kind)
        assertEquals(PrimaryAction.OPEN_MAILTO, email.primaryAction)
        assertEquals("Hello", email.fields["subject"])

        val sms = PayloadParser.parse("SMSTO:+79005553535:Code 1234", UiLang.EN)
        assertEquals(PayloadKind.SMS, sms.kind)
        assertEquals(PrimaryAction.SEND_SMS, sms.primaryAction)
        assertEquals("Code 1234", sms.fields["body"])

        val geo = PayloadParser.parse("geo:55.7558,37.6173?q=Moscow", UiLang.RU)
        assertEquals(PayloadKind.GEO, geo.kind)
        assertEquals(PrimaryAction.OPEN_MAP, geo.primaryAction)
        assertEquals("55.7558", geo.fields["lat"])
        assertEquals("Moscow", geo.title)

        val crypto = PayloadParser.parse("ton://transfer/EQD4FPq-PRDieyQKkizFTRtSDyucUIqrj0v_zXJmqaDp6_0t?amount=500000000", UiLang.EN)
        assertEquals(PayloadKind.CRYPTO, crypto.kind)
        assertEquals("TON", crypto.fields["currency"])

        val plain = PayloadParser.parse("Just a regular note 12345", UiLang.EN)
        assertEquals(PayloadKind.TEXT, plain.kind)
        assertEquals(PrimaryAction.COPY_TEXT, plain.primaryAction)
    }

    // -------------------------------------------------------------------------
    // 2. Security Shield Rules
    // -------------------------------------------------------------------------

    @Test
    fun `security shield blocks javascript, data, file and intent schemes as DANGER`() {
        for (malicious in listOf(
            "javascript:alert(document.cookie)",
            "data:text/html,<script>alert(1)</script>",
            "file:///etc/hosts",
            "intent://scan/#Intent;scheme=evil;end",
        )) {
            val result = PayloadParser.parse(malicious, UiLang.EN)
            assertEquals(PayloadKind.URL, result.kind)
            assertEquals(RiskLevel.DANGER, result.riskLevel, "Expected DANGER for $malicious")
            assertTrue(result.riskReasons.isNotEmpty())
        }
    }

    @Test
    fun `security shield flags Punycode homograph and raw IP URLs as CAUTION`() {
        val puny = PayloadParser.parse("https://xn--pple-43d.com/account", UiLang.EN)
        assertEquals(RiskLevel.CAUTION, puny.riskLevel)
        assertTrue(puny.riskReasons.any { it.contains("Punycode", ignoreCase = true) })

        val rawIp = PayloadParser.parse("https://192.168.1.42/panel", UiLang.RU)
        assertEquals(RiskLevel.CAUTION, rawIp.riskLevel)
        assertTrue(rawIp.riskReasons.any { it.contains("IP", ignoreCase = true) })
    }

    @Test
    fun `security shield flags APK download and HTTP phishing login as DANGER`() {
        val apk = PayloadParser.parse("https://example.org/files/update.apk", UiLang.EN)
        assertEquals(RiskLevel.DANGER, apk.riskLevel)

        val httpLogin = PayloadParser.parse("http://insecure-bank.example/login?next=pay", UiLang.RU)
        assertEquals(RiskLevel.DANGER, httpLogin.riskLevel)
    }

    // -------------------------------------------------------------------------
    // 3. Multi-pass QrDecoder Pure-JVM Pixel Buffer Tests
    // -------------------------------------------------------------------------

    @Test
    fun `QrDecoder decodes normal, inverted dark-mode, and small tiled QR pixel buffers`() {
        // 1. Standard QR
        val normalPixels = renderQrPixels("https://screenqr.app/test", 240, inverted = false)
        val normalSummary = QrDecoder.decodePixels(normalPixels, 240, 240)
        assertEquals(1, normalSummary.detections.size)
        assertEquals("https://screenqr.app/test", normalSummary.detections[0].rawText)

        // 2. Inverted dark-mode QR (white modules on dark slate background)
        val invertedPixels = renderQrPixels("WIFI:T:WPA;S:DarkModeNet;P:secret123;;", 240, inverted = true)
        val invertedSummary = QrDecoder.decodePixels(invertedPixels, 240, 240)
        assertEquals(1, invertedSummary.detections.size)
        assertEquals("WIFI:T:WPA;S:DarkModeNet;P:secret123;;", invertedSummary.detections[0].rawText)

        // 3. Small QR placed in bottom-right corner of a 1080x1920 phone screenshot (tests 2x2 tiled rescue)
        val canvasW = 1080
        val canvasH = 1920
        val canvas = IntArray(canvasW * canvasH) { 0xFF0B0F17.toInt() }
        val smallSize = 180
        val smallQr = renderQrPixels("https://qr.nspk.ru/DEMO123?sum=50000", smallSize, inverted = false)
        val offsetX = canvasW - smallSize - 40
        val offsetY = canvasH - smallSize - 60
        for (y in 0 until smallSize) {
            System.arraycopy(smallQr, y * smallSize, canvas, (offsetY + y) * canvasW + offsetX, smallSize)
        }
        val tiledSummary = QrDecoder.decodePixels(canvas, canvasW, canvasH, deep = true)
        assertEquals(1, tiledSummary.detections.size)
        val det = tiledSummary.detections[0]
        assertEquals("https://qr.nspk.ru/DEMO123?sum=50000", det.rawText)
        assertTrue(det.boundingBox.left >= offsetX - 30)
        assertTrue(det.boundingBox.top >= offsetY - 30)
    }

    private fun renderQrPixels(text: String, size: Int, inverted: Boolean): IntArray {
        val hints = mapOf(
            EncodeHintType.CHARACTER_SET to "UTF-8",
            EncodeHintType.ERROR_CORRECTION to ErrorCorrectionLevel.M,
            EncodeHintType.MARGIN to 2,
        )
        val matrix = QRCodeWriter().encode(text, BarcodeFormat.QR_CODE, size, size, hints)
        val fg = if (inverted) 0xFFFFFFFF.toInt() else 0xFF000000.toInt()
        val bg = if (inverted) 0xFF0B0F17.toInt() else 0xFFFFFFFF.toInt()
        val pixels = IntArray(size * size)
        for (y in 0 until size) {
            val row = y * size
            for (x in 0 until size) {
                pixels[row + x] = if (matrix.get(x, y)) fg else bg
            }
        }
        return pixels
    }
}
