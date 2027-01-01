package com.aliothmoon.maafw.gearopt.extract

import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import androidx.core.content.ContextCompat
import com.aliothmoon.maafw.BuildConfig
import com.aliothmoon.maafw.privileged.RootManager
import com.aliothmoon.maafw.privileged.ShizukuManager
import com.aliothmoon.maafw.privileged.ShizukuSpawner
import com.aliothmoon.maafw.gearopt.GearExtractDoors
import com.aliothmoon.maafw.privileged.SuSpawner
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.io.IOException
import java.net.DatagramSocket
import java.net.Socket
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import timber.log.Timber

/** v0.3.14. What the extraction needs of this device, as EAB has it of Windows (설계 §9.4): the key in the Android
 *  keystore, the registration and the consent in the app's own files, the capture through a VPN connection that only
 *  the game goes through, and the game's restart through a privileged shell. */

/** The signing keys in the Android keystore: one ECDSA P-256 key per alias, never exportable, its public half as DER. */
class KeystoreSigners : GearSignerFactory {
    private val store = KeyStore.getInstance(ANDROID).apply { load(null) }

    override fun open(alias: String): GearSigner? {
        val key = store.getKey(alias, null) as? PrivateKey ?: return null
        val certificate = store.getCertificate(alias) ?: return null
        return KeystoreKey(key, certificate.publicKey.encoded)
    }

    override fun create(alias: String): GearSigner {
        val pair = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, ANDROID).apply {
            initialize(
                KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN or KeyProperties.PURPOSE_VERIFY)
                    .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_SHA256)
                    .build(),
            )
        }.generateKeyPair()
        return KeystoreKey(pair.private, pair.public.encoded)
    }

    override fun delete(alias: String) {
        if (store.containsAlias(alias)) store.deleteEntry(alias)
    }

    private class KeystoreKey(private val key: PrivateKey, override val publicDer: ByteArray) : GearSigner {
        override fun signDer(data: ByteArray): ByteArray =
            Signature.getInstance("SHA256withECDSA").apply { initSign(key); update(data) }.sign()
    }

    private companion object {
        const val ANDROID = "AndroidKeyStore"
    }
}

@Serializable
private class Kept(val device: String, val keyAlias: String, val publicKey: String)

/** The registration as one JSON file, replaced whole or not at all. */
class FileRegistrationStore(private val file: File) : GearRegistrationStore {
    private val json = Json { ignoreUnknownKeys = true }

    override fun load(): GearRegistration? {
        val text = file.takeIf { it.isFile }?.readText(Charsets.UTF_8) ?: return null
        val kept = json.decodeFromString(Kept.serializer(), text)
        return GearRegistration(kept.device, kept.keyAlias, kept.publicKey)
    }

    override fun save(value: GearRegistration) {
        file.parentFile?.mkdirs()
        val temp = File(file.parentFile, file.name + ".tmp")
        temp.writeText(json.encodeToString(Kept.serializer(), Kept(value.device, value.keyAlias, value.publicKey)), Charsets.UTF_8)
        if (!temp.renameTo(file)) {
            temp.delete()
            throw IOException("the registration could not be kept")
        }
    }

    override fun clear() {
        file.delete()
    }
}

/** The user's consent to the extraction, kept as a marker file: there while agreed. */
class FileConsent(private val marker: File) {
    fun given(): Boolean = marker.isFile

    fun give() {
        marker.parentFile?.mkdirs()
        marker.writeText("v1\n", Charsets.UTF_8)
    }
}

/** The sockets of the relay, each kept out of the VPN connection it serves: without that they would loop back into it. */
class VpnSockets(private val protect: (Socket) -> Unit, private val protectDatagram: (DatagramSocket) -> Boolean) : Sockets {
    constructor(service: android.net.VpnService) : this({ service.protect(it) }, { service.protect(it) })

    override fun stream(host: ByteArray, port: Int): Upstream = SocketUpstream(host, port, protect)

    override fun datagram(): DatagramSocket = DatagramSocket().also { protectDatagram(it) }
}

/** v0.3.14. The one capture a process may have at a time (설계 §9.3): the service that holds the connection and the
 *  course that reads it find each other here. Everything is told once, on the main thread: the ending by time, by
 *  failure or by the system's hand; and the course's own end of the recording, which the service watches to let the
 *  connection go. Nothing is written anywhere. */
object GearCaptureHolder {
    private val lock = Any()
    private val main = Handler(Looper.getMainLooper())
    private var relay: TunRelay? = null
    private var recorder = ResponseRecorder()
    private var tell: ((String) -> Unit)? = null
    private var ready: CompletableDeferred<Unit>? = null
    private var told = false
    private var endedByHand = false
    private var watching: (() -> Unit)? = null

    /** The course begins: completes when the relay runs, or refuses with [CaptureRefused]. */
    fun begin(onEnded: (String) -> Unit): CompletableDeferred<Unit> = synchronized(lock) {
        check(relay == null && ready == null) { "a capture is already going on" }
        recorder = ResponseRecorder()
        tell = onEnded
        told = false
        endedByHand = false
        CompletableDeferred<Unit>().also { ready = it }
    }

    /** The service has the connection: the relay starts, and the course is let go. */
    fun attach(tun: Tun, sockets: Sockets) = synchronized(lock) {
        check(relay == null) { "a capture is already going on" }
        val made = TunRelay(tun, sockets, recorder,
            onState = { state -> end(if (state == ResponseRecorder.State.TIMED_OUT) "timeout" else "no_packets") },
            onFailed = { failed ->
                Timber.w(failed, "the gear capture ended by a failure")
                end("failed")
            })
        relay = made
        made.start()
        ready?.complete(Unit)
    }

    /** The service could not open the connection. */
    fun refuse(code: String) = synchronized(lock) {
        ready?.completeExceptionally(CaptureRefused(code))
        ready = null
    }

    /** The course gave up waiting for the service: whatever comes up later is let go at once. */
    fun abandon() = synchronized(lock) {
        ready = null
        endedByHand = true
    }

    /** 끝내기, or the course's own end of the recording: the relay stops, and waits for its thread; what was recorded
     *  stays for the sending. */
    fun stop() {
        synchronized(lock) {
            endedByHand = true
            told = true                                   // ended by hand: no ending of the capture's own is waited for
            ready = null
            relay?.close()
            watching?.let { main.post(it) }
        }
    }

    /** Whether the recording was ended by hand: the service then lets the connection go. */
    val ended: Boolean get() = synchronized(lock) { endedByHand }

    /** The service asks to be told when the recording was ended by hand — at once, if it already was. */
    fun watch(onEnded: () -> Unit) = synchronized(lock) {
        watching = onEnded
        if (endedByHand) main.post(onEnded)
    }

    /** The system or the user took the connection away. */
    fun revoked() = end("revoked")

    /** The service is gone: the connection with it. */
    fun gone() = synchronized(lock) {
        relay?.close()
        relay = null
        end("revoked")
    }

    fun blocks(): List<ByteArray> = synchronized(lock) { recorder.blocks() }

    fun recordingLeft(): Long? = synchronized(lock) { recorder.recordingLeft() }

    private fun end(how: String) {
        synchronized(lock) {
            if (told) return
            told = true
            tell?.let { main.post { it(how) } }
        }
    }
}

/** v0.3.14. The game's restart through a privileged shell, as EAB's `restart` judges it (설계 §9.4): the game stopped
 *  and started again by its activity; a failed exit or the shell's own "Error" is a failed restart. Without a shell the
 *  user restarts it, and the course only waits — EAB's manual way. */
object GearGameRestart {
    /** EAB's own: the global game and its activity. */
    const val GOOGLE = "com.stove.epic7.google"
    const val ACTIVITY = "com.stove.epic7.google/kr.supercreative.epic7.AppActivity"

    /** The game's packages this app knows of; the one that is installed is the one restarted and relayed. */
    val PACKAGES = listOf(GOOGLE, "com.stove.epic7.kr")

    /** The shell's command for the first of [installed] that is the game: its answer and its exit code on stdout, so
     *  that either shell reads them alike. Null when the game is not among [installed]. */
    fun command(installed: List<String>): String? {
        val game = PACKAGES.firstOrNull { it in installed } ?: return null           // EAB's own first, when both are there
        val component = if (game == GOOGLE) ACTIVITY else "\$(cmd package resolve-activity --brief $game | tail -n 1)"
        return "am start -S -n $component 2>&1; echo rc=\$?"
    }

    /** EAB's judgement of the shell's answer. */
    fun succeeded(answer: List<String>): Boolean = answer.none { it.startsWith("Error") } && answer.any { it.trim() == "rc=0" }
}

/** A debug build alone reads these: what a test on an emulator writes into the app's own files (`run-as`), for a
 *  capture played against a server of the developer's and through a package of their choosing. A release reads none of
 *  it and speaks to EAB's server alone. (A system property set over adb is not seen by `System.getProperty`: that
 *  reads the table the process started with.) */
internal object GearDebug {
    const val SERVER = "debug-server"
    const val ALLOWED = "debug-allowed"

    fun server(filesDir: File): String? = read(filesDir, SERVER)

    fun allowed(filesDir: File): String? = read(filesDir, ALLOWED)

    private fun read(filesDir: File, name: String): String? {
        if (!BuildConfig.DEBUG) return null
        return runCatching { File(File(filesDir, "gearopt"), name).takeIf { it.isFile }?.readText(Charsets.UTF_8)?.trim() }
            .getOrNull()?.takeIf { it.isNotEmpty() }
    }
}

/** EAB's course on this device, behind the tab's door. [shell] runs one command in a privileged shell and answers with
 *  its output, or null when there is none; the tests give their own. The server is EAB's (GearDebug in a debug build). */
class AndroidExtractDoors(
    private val context: Context,
    filesDir: File,
    baseUrl: String? = GearDebug.server(filesDir),
    private val shell: (String) -> List<String>? = ::runWithShell,
) : GearExtractDoors {
    private val server = GearApi(baseUrl ?: GearApi.DEFAULT_BASE_URL)

    override val api: GearApi get() = server
    // the keystore is opened the first time a key is asked for, not when the door is made: the door is made with the app
    private val keys = object : GearSignerFactory {
        private val made by lazy { KeystoreSigners() }
        override fun open(alias: String): GearSigner? = made.open(alias)
        override fun create(alias: String): GearSigner = made.create(alias)
        override fun delete(alias: String) = made.delete(alias)
    }
    override val device = GearDevice(server, FileRegistrationStore(File(File(filesDir, "gearopt"), "device.json")), keys)
    private val consent = FileConsent(File(File(filesDir, "gearopt"), "consent"))
    override val files: ExtractFiles = FolderExtractFiles(File(filesDir, "gears"), File(File(filesDir, "gearopt"), "catalog-cache.json"))

    override fun consented(): Boolean = consent.given()

    override fun agree() = consent.give()

    override fun capture(): Capture = ServiceCapture(context)

    override suspend fun restartGame(): Boolean? {
        val installed = runCatching { context.packageManager.getInstalledApplications(0).map { it.packageName } }.getOrDefault(emptyList())
        val command = GearGameRestart.command(installed) ?: return null               // the game is not installed
        val answer = withContext(Dispatchers.IO) { shell(command) } ?: return null   // no shell at hand: the user restarts it
        return GearGameRestart.succeeded(answer)
    }

    private companion object {
        /** The first shell that is granted answers; null when there is none. */
        fun runWithShell(command: String): List<String>? = when {
            ShizukuManager.isGranted() -> runCatching { ShizukuSpawner.run(command) }.getOrNull()
            RootManager.isGranted() -> runCatching { SuSpawner.run(command) }.getOrNull()
            else -> null
        }
    }
}

/** v0.3.14. The capture as the tab's course has it: the service's connection, through [GearCaptureHolder]. */
class ServiceCapture(private val context: Context) : Capture {
    override suspend fun start(onEnded: (String) -> Unit) {
        val ready = GearCaptureHolder.begin(onEnded)
        try {
            ContextCompat.startForegroundService(context, Intent(context, GearCaptureService::class.java).setAction(GearCaptureService.START))
        } catch (denied: Exception) {
            Timber.w(denied, "the gear capture's service could not be started")
            GearCaptureHolder.abandon()
            throw CaptureRefused("vpn")
        }
        // the service comes up on its own time; when it does not, nothing is waited for any longer
        if (withTimeoutOrNull(GearCaptureService.START_MILLIS) { ready.await(); true } != true) {
            GearCaptureHolder.abandon()
            throw CaptureRefused("vpn")
        }
    }

    override fun stop() = GearCaptureHolder.stop()

    override fun blocks(): List<ByteArray> = GearCaptureHolder.blocks()

    override fun recordingLeft(): Long? = GearCaptureHolder.recordingLeft()
}
