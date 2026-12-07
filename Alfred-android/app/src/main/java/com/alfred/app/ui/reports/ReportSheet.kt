package com.alfred.app.ui.reports

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.alfred.app.net.MonthlyReport
import com.alfred.app.net.ReportSection
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary

/** Il resoconto del mese: una parte per agent (nutrizionista, personal trainer, tutor) con i numeri in evidenza. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ReportSheet(report: MonthlyReport, onDismiss: () -> Unit) {
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheet, containerColor = Color.White) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 20.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Text("📊 ${report.title}", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            report.sections.forEach { SectionBlock(it) }
            Text("I numeri vengono dall'app (pasti, spunte, coach, ripassi); il commento è dei tuoi agent. " +
                "Per domande, scrivi in chat: il resoconto è nella conversazione.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }
    }
}

@Composable
private fun SectionBlock(s: ReportSection) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("${s.emoji} ${s.label}", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        if (s.stats.isNotEmpty()) Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            s.stats.forEach { st ->
                Column(
                    Modifier.weight(1f).clip(RoundedCornerShape(12.dp)).background(OrangeSoft).padding(10.dp),
                ) {
                    Text(st.value, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold,
                        color = OrangeDark, maxLines = 1)
                    Text(st.label, style = MaterialTheme.typography.labelSmall, color = TextSecondary, maxLines = 2)
                }
            }
        }
        Text(s.text, style = MaterialTheme.typography.bodyMedium)
    }
}
