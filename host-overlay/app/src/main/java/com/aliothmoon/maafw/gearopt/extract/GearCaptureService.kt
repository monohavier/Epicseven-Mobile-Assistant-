package com.aliothmoon.maafw.gearopt.extract

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Intent
import android.net.VpnService
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.ParcelFileDescriptor
import android.system.Os
import android.system.OsConstants
import androidx.core.app.NotificationCompat
import com.aliothmoon.maafw.MainActivity
import com.aliothmoon.maafw.R
import com.aliothmoon.maafw.service.SpecialUseFgsGate
import timber.log.Timber
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.io.InterruptedIOException

/** v0.3.14. The connection through which the game's traffic is read (설계 §9.3): a VPN that only the game goes
 *  through, IPv4 only, up while an extraction's capture lasts and no longer. Nothing is changed on the way (설계 §9.1):
 *  the relay hands the game its server's bytes as they came, and keeps what the server answered on the two service
 *  ports. The system's leave is asked by the tab before the service starts; the user's consent before that. The
 *  service is never started from outside to be stopped — the tab's course ends the recording through
 *  [GearCaptureHolder], and the service lets the connection go when it is told. */
class GearCaptureService : VpnService() {
    private var connection: ParcelFileDescriptor? = null

    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, "장비 추출", NotificationManager.IMPORTANCE_LOW),
        )
        GearCaptureHolder.watch { if (connection != null) letGo() }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        SpecialUseFgsGate.startForeground(this, NOTICE, notification())
        if (intent?.action != START || GearCaptureHolder.ended) {                // given up before this came up
            stopSelf()
            return START_NOT_STICKY
        }
        val tun = runCatching { establish() }
            .onFailure { Timber.w(it, "the gear capture's connection could not be made") }
            .getOrNull()
        if (tun == null) {                                                      // refused: the system's leave is missing, or another VPN holds it
            GearCaptureHolder.refuse("vpn")
            stopSelf()
            return START_NOT_STICKY
        }
        connection = tun
        GearCaptureHolder.attach(RelayTun(blocking(tun)), VpnSockets(this))
        return START_NOT_STICKY
    }

    /** The system, or the user from the settings, took the connection away. */
    override fun onRevoke() {
        GearCaptureHolder.revoked()
        letGo()
    }

    override fun onDestroy() {
        GearCaptureHolder.gone()
        letGo()
        GearCaptureHolder.watch {}                                              // no service of this kind any more
        super.onDestroy()
    }

    private fun letGo() {
        if (connection == null) return
        GearCaptureHolder.gone()                                                // the relay first, and its thread with it
        try {
            connection?.close()                                                 // the connection goes with its descriptor
        } catch (closed: IOException) {
            Timber.w(closed, "the gear capture's connection was already gone")
        }
        connection = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun establish(): ParcelFileDescriptor? = Builder()
        .setSession("EAB 장비 추출")
        .setMtu(Ip4.MTU)
        .addAddress(TUN_ADDRESS, TUN_PREFIX)
        .addRoute("0.0.0.0", 0)
        .apply {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) setBlocking(true)
            for (game in relayed()) addAllowedApplication(game)
        }
        .establish()

    /** The descriptor in blocking mode whatever the builder made of it: a read waits for a packet, it never answers
     *  "nothing yet" — which a non-blocking descriptor does from the start. */
    private fun blocking(tun: ParcelFileDescriptor): ParcelFileDescriptor = runCatching {
        val fd = tun.fileDescriptor
        val flags = Os.fcntlInt(fd, OsConstants.F_GETFL, 0)
        if (flags and OsConstants.O_NONBLOCK != 0) {
            Timber.w("the gear capture's descriptor was not blocking: made so")
            Os.fcntlInt(fd, OsConstants.F_SETFL, flags and OsConstants.O_NONBLOCK.inv())
        }
        tun
    }.getOrElse { failed ->
        Timber.w(failed, "the gear capture's descriptor's mode could not be read: left as it is")
        tun
    }

    /** The game's packages that are installed; in a debug build, one more named by the developer for a test. */
    private fun relayed(): List<String> {
        val installed = runCatching { packageManager.getInstalledApplications(0).map { it.packageName } }.getOrDefault(emptyList()).toSet()
        val games = GearGameRestart.PACKAGES.filter { it in installed }
        val extra = GearDebug.allowed(filesDir)?.takeIf { it in installed }
        if (games.isEmpty() && extra == null) Timber.w("no game is installed: nothing will go through the gear capture's connection")
        return games + listOfNotNull(extra)
    }

    private fun notification(): Notification = NotificationCompat.Builder(this, CHANNEL)
        .setSmallIcon(R.drawable.ic_notification)
        .setContentTitle("장비 추출")
        .setContentText("게임 서버의 응답을 읽고 있습니다. 끝내려면 앱으로 돌아가 주세요.")
        .setOngoing(true)
        .setOnlyAlertOnce(true)
        .setContentIntent(PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE))
        .build()

    /** The tun as the relay reads and writes it: the descriptor's two streams, nothing more. */
    private class RelayTun(tun: ParcelFileDescriptor) : Tun {
        private val input = FileInputStream(tun.fileDescriptor)
        private val output = FileOutputStream(tun.fileDescriptor)
        private val buffer = ByteArray(65_536)

        override fun read(): ByteArray? {
            while (true) {
                val size = try {
                    input.read(buffer)
                } catch (interrupted: InterruptedIOException) {
                    // a signal cut the read — the runtime's own, when it holds every thread for a moment. Not the end:
                    // read again. (Seen on an emulator the moment the relay starts: taken for the end, nothing was
                    // ever relayed.)
                    continue
                }
                if (size < 0) return null                                           // the connection is gone
                if (size > 0) return buffer.copyOf(size)
                Timber.w("the gear capture's descriptor answered nothing: read again")   // never, in blocking mode
            }
        }

        override fun write(packet: ByteArray) {
            while (true) {
                try {
                    output.write(packet)                                            // a packet goes in whole, or not yet
                    return
                } catch (interrupted: InterruptedIOException) {
                    Timber.w(interrupted, "the gear capture's write was cut: written again")
                }
            }
        }
    }

    companion object {
        const val START = "com.aliothmoon.maafw.gearopt.extract.START"
        const val CHANNEL = "eab_gear_capture"
        const val NOTICE = 0x4EA9

        /** How long the course waits for the service to come up with its connection. */
        const val START_MILLIS = 10_000L

        /** The relay's address on the connection, and the game's side of it (설계 §9.3). */
        const val TUN_ADDRESS = "10.111.222.1"
        const val TUN_PREFIX = 24

    }
}
