package com.codevault.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.app.PendingIntent
import android.os.Build
import android.util.Base64
import androidx.work.Worker
import androidx.work.WorkerParameters
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.ExistingWorkPolicy
import androidx.work.Constraints
import androidx.work.NetworkType
import androidx.work.workDataOf
import androidx.work.WorkManager
import java.util.concurrent.TimeUnit
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import javax.crypto.Cipher
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import java.security.KeyStore

class ExportStatusWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        val jobId = inputData.getString(KEY_JOB_ID) ?: return Result.failure()
        return try {
            val prefs = applicationContext.getSharedPreferences("codevault_device_session", Context.MODE_PRIVATE)
            val ivText = prefs.getString("iv", "") ?: ""
            val cipherText = prefs.getString("ciphertext", "") ?: ""
            if (ivText.isBlank() || cipherText.isBlank()) {
                notify("PDF archive needs attention", "Open CodeVault to reconnect and check export history.")
                return Result.failure()
            }
            val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            val key = store.getKey("CodeVaultDeviceSessionKey", null) as? SecretKey
                ?: return Result.failure()
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, Base64.decode(ivText, Base64.NO_WRAP)))
            val token = String(cipher.doFinal(Base64.decode(cipherText, Base64.NO_WRAP)), Charsets.UTF_8)
            val connection = (URL("https://codevault-edge.samzthedesigner.workers.dev/api/exports/$jobId").openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 15000
                readTimeout = 20000
                setRequestProperty("Authorization", "Bearer $token")
                setRequestProperty("Accept", "application/json")
            }
            val code = connection.responseCode
            if (code == 401 || code == 403) {
                connection.disconnect()
                notify("PDF archive needs attention", "Open CodeVault to reconnect and check export history.")
                return Result.failure()
            }
            if (code >= 500 || code == 429) {
                connection.disconnect()
                scheduleNext(jobId)
                return Result.success()
            }
            if (code !in 200..299) {
                connection.disconnect()
                notify("PDF archive status unavailable", "Open CodeVault and check PDF export history.")
                return Result.failure()
            }
            val payload = connection.inputStream.bufferedReader().use { it.readText() }
            connection.disconnect()
            val job = JSONObject(payload)
            when (job.optString("status")) {
                "completed" -> {
                    notify("PDF archive is ready", "${job.optInt("total_pdfs")} PDF files are ready. Open CodeVault to download the ZIP archive.")
                    Result.success()
                }
                "failed" -> {
                    notify("PDF archive failed", job.optString("error", "Open CodeVault for details."))
                    Result.success()
                }
                else -> { scheduleNext(jobId); Result.success() }
            }
        } catch (_: Exception) {
            scheduleNext(jobId)
            Result.success()
        }
    }

    private fun scheduleNext(jobId: String) {
        val constraints = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
        val next = OneTimeWorkRequestBuilder<ExportStatusWorker>()
            .setInputData(workDataOf(KEY_JOB_ID to jobId))
            .setConstraints(constraints)
            .setInitialDelay(20, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(applicationContext).enqueueUniqueWork("codevault-export-" + jobId, ExistingWorkPolicy.APPEND_OR_REPLACE, next)
    }

    private fun notify(title: String, message: String) {
        val manager = applicationContext.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val channelId = "codevault_pdf_exports"
        if (Build.VERSION.SDK_INT >= 26 && manager.getNotificationChannel(channelId) == null) {
            manager.createNotificationChannel(NotificationChannel(channelId, "PDF archive updates", NotificationManager.IMPORTANCE_DEFAULT))
        }
        @Suppress("DEPRECATION")
        val builder = if (Build.VERSION.SDK_INT >= 26) {
            Notification.Builder(applicationContext, channelId)
        } else {
            Notification.Builder(applicationContext)
        }
        val openApp = Intent(applicationContext, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra("open_export_history", true)
        }
        val pendingIntent = PendingIntent.getActivity(
            applicationContext, 7301, openApp,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val notification = builder.setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setContentTitle(title)
            .setContentText(message)
            .setStyle(Notification.BigTextStyle().bigText(message))
            .setContentIntent(pendingIntent)
            .setAutoCancel(true)
            .build()
        try {
            manager.notify(jobIdNotificationId(title, message), notification)
        } catch (_: SecurityException) {
            // Notifications may be disabled by the user; background monitoring must still finish.
        }
    }

    private fun jobIdNotificationId(title: String, message: String): Int = (title + message).hashCode()

    companion object {
        const val KEY_JOB_ID = "export_job_id"
    }
}
