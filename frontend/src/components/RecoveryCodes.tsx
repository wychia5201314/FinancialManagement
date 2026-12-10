import { Alert, Button, Code, Group, SimpleGrid, Stack, Text } from "@mantine/core";

export function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const download = () => {
    const blob = new Blob(
      [`Financial Management recovery codes\nEach code works once.\n\n${codes.join("\n")}\n`],
      { type: "text/plain" },
    );
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <Stack>
      <Alert color="yellow" title="Save your recovery codes">
        If you lose your phone, each of these codes lets you sign in once. Store them somewhere safe and
        offline, such as a password manager or printed paper. They will not be shown again.
      </Alert>
      <SimpleGrid cols={2} spacing="xs">
        {codes.map((c) => (
          <Code key={c} fz="md" ta="center">
            {c}
          </Code>
        ))}
      </SimpleGrid>
      <Group justify="space-between">
        <Button variant="default" onClick={download}>
          Download as text file
        </Button>
        <Button onClick={onDone}>I have saved them</Button>
      </Group>
      <Text size="xs" c="dimmed">
        Lost them? You can generate a new set from Settings while signed in.
      </Text>
    </Stack>
  );
}
