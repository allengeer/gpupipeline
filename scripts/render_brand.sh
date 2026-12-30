#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
brand=SwiftClient/Branding
host=SwiftClient/Sources/GPUWidgetHost/Assets.xcassets
widget=SwiftClient/Sources/GPUPipelineWidget/Assets.xcassets
{
cat <<'SVG'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" role="img" aria-label="GPU Pipeline">
  <defs>
    <linearGradient id="body" x2="0.35" y2="1">
      <stop stop-color="#344E76"/><stop offset=".53" stop-color="#142743"/><stop offset="1" stop-color="#071125"/>
    </linearGradient>
    <linearGradient id="rim" x2="0" y2="1">
      <stop stop-color="#6582A6"/><stop offset="1" stop-color="#182844"/>
    </linearGradient>
  </defs>
  <rect x="47" y="51" width="418" height="418" rx="98" fill="#000" opacity=".14"/>
  <rect x="48" y="48" width="416" height="416" rx="96" fill="url(#body)" stroke="url(#rim)" stroke-width="3"/>
  <g transform="translate(66 66) scale(.95)">
SVG
sed '1d;$d' "$brand/mark.svg"
echo '</g></svg>'
} > "$brand/gpupipeline-icon.svg"
cp "$brand/gpupipeline-icon.svg" .
rsvg-convert -w 512 gpupipeline-icon.svg > "$brand/gpupipeline-icon-512.png"
for file in "$host"/AppIcon.appiconset/*.png; do
  base=$(basename "$file")
  size=${base%%x*}
  [[ $base == *-2x.png ]] && size=$((size*2))
  rsvg-convert -w "$size" gpupipeline-icon.svg > "$file"
done
rsvg-convert -w 400 "$brand/mark.svg" > "$widget/GPUPipelineMark.imageset/gpupipeline-mark.png"
rsvg-convert -w 36 "$brand/menu.svg" > "$host/GPUPipelineMark.imageset/gpupipeline-mark.png"
mkdir -p SwiftClient/Sources/GPUPipelineMonitor/Resources
cp "$widget/GPUPipelineMark.imageset/gpupipeline-mark.png" SwiftClient/Sources/GPUPipelineMonitor/Resources/
for state in Idle Offline Loading; do
  dir="$widget/Butler$state.imageset"
  mkdir -p "$dir"
  echo '{"images":[{"filename":"face.png","idiom":"universal"}],"info":{"author":"xcode","version":1}}' >"$dir/Contents.json"
  case "$state" in
    Idle) eyes='M126 202Q141 181 156 202M244 202Q259 181 274 202'; mouth='M182 224Q200 244 218 224'; color='#7DFFED' ;;
    Offline) eyes='M126 202H156M244 202H274'; mouth='M187 232H213'; color='#9DABC1' ;;
    Loading) eyes='M124 185L145 199L124 213M248 185L269 199L248 213'; mouth='M186 227Q200 240 214 227'; color='#FFD38B' ;;
  esac
  sed -e "s/M141 188V209M259 188V209/$eyes/" -e "s/M182 224Q200 244 218 224/$mouth/" -e "s/#7DFFED/$color/g" -e 's/stroke-width="23"/stroke-width="13" fill="none"/' "$brand/mark.svg" | rsvg-convert -w 400 > "$dir/face.png"
done
{
  echo '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 260" role="img" aria-label="GPU Pipeline by Lone Star Observatories">'
  echo '<g transform="translate(8 10) scale(.6)">'
  sed '1d;$d' "$brand/mark.svg"
  echo '</g>'
  echo '<g font-family="Helvetica Neue, Helvetica, Arial, sans-serif" fill="#091225">'
  echo '<text x="278" y="145" font-size="129" font-weight="700" letter-spacing="-6">GPU Pipeline</text>'
  echo '<text x="285" y="203" font-size="29" font-weight="600" letter-spacing="7">LONE STAR OBSERVATORIES</text>'
  echo '</g></svg>'
} > "$brand/wordmark.svg"
