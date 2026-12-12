package com.aliothmoon.maafw.gearopt

import android.content.Context
import androidx.lifecycle.ViewModel
import com.aliothmoon.maafw.di.viewModelModule
import io.mockk.every
import io.mockk.mockk
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.koin.android.ext.koin.androidContext
import org.koin.dsl.koinApplication
import java.io.File

/** The gear definitions as the app declares them (the host's `viewModelModule`, patch 0008): what the view model
 *  asks for is what the module gives. The first build of v0.3.10 declared the files under the class
 *  `AndroidGearFiles` while the view model asked for the interface `GearFiles`; the page next to 작업 is composed
 *  when 작업 opens, so opening 작업 stopped the app (Koin: "No definition found"). */
@OptIn(ExperimentalCoroutinesApi::class)
class GearKoinWiringTest {
    private val dispatcher = StandardTestDispatcher()

    @Before
    fun main() = Dispatchers.setMain(dispatcher)

    @After
    fun reset() = Dispatchers.resetMain()

    @Test
    fun theViewModelIsMadeByTheApplicationWithTheFilesItAsksFor() {
        val files = File(System.getProperty("java.io.tmpdir"), "gear-koin-test-${System.nanoTime()}")
        val context = mockk<Context>()
        every { context.filesDir } returns files
        // The definitions are lazy: only the gear ones are asked for, so nothing else touches Android
        val koin = koinApplication {
            androidContext(context)
            modules(viewModelModule)
        }.koin

        try {
            assertTrue(koin.get<GearFiles>() is AndroidGearFiles)
            val viewModel = koin.get<GearOptimizerViewModel>()
            assertTrue(viewModel is ViewModel)
        } finally {
            koin.close()
        }
    }
}
