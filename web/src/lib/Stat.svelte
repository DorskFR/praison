<script lang="ts">
	import { Card, KeyValue, type KeyValueRow, Text } from '@dorsk/tsumikit';

	let { title, rows }: { title: string; rows: KeyValueRow[] } = $props();
</script>

<Card padding="sm">
	<Text variant="label" tone="muted">{title}</Text>
	<div class="rows"><KeyValue {rows} dense align="end" /></div>
</Card>

<style>
	.rows > :global(dl) {
		grid-template-columns: auto minmax(0, 1fr);
	}
</style>
