# Narracao com a voz em ingles do proprio Windows (gratis, sem internet).
param([string]$Saida)
Add-Type -AssemblyName System.Speech
$v = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v.SelectVoice('Microsoft Zira Desktop'); $v.Rate = 1
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(44100, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$cenas = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'cenas.json') | ConvertFrom-Json
foreach ($c in $cenas) { $i = 0; foreach ($f in $c.say) {
  $v.SetOutputToWaveFile((Join-Path $Saida ("v{0}_{1}.wav" -f $c.id, $i)), $fmt)
  $v.Speak($f.Replace('Balik Rumah', 'Bah-lik Roo-mah')); $i++ } }
$v.Dispose()
